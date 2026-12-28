"""PAD-2496 on the P-ROC games (Rick and Morty, Alice Cooper, American Pinball, Dutch Pinball): the awards that end a
co-op or teams game, the characters its players pick, and a handicap level's own ball save. A stand-in game."""
import importlib.util
import os
import types

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _load(name, *path):
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, *path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


CO = _load("pad_t2137_for_2496", "tests", "test_pad2137_spooky_proc_pinheck.py")
MJ = _load("pad_mkjjp_for_2496", "tools", "jjp_emu", "mkjjpmodes.py")
def test_the_dp_host_loads_the_cards_as_the_shared_join_does():
    src = open(os.path.join(ROOT, "tools", "proc_modes", "padmodes_dp.py"), encoding="utf-8").read()
    assert src.index("pm.load_coop(title)") < src.index("pm.load_cards(title)")      # the rig: no list, no awards without it


MODE = "name = A\nstart = leftInlane\nshots = slingRight\nseconds = 20\ncomplete = 4\npoints = 1000\n"
CHARS = "coop = on\ncharacters = on\ncharacter_buttons = leftInlane rightInlane spinner\n"


class _Save:
    """procgame.modes.BallSave as the runtime meets it."""

    def __init__(self, left=0):
        self.timer, self.started = left, []

    def is_active(self):
        return self.timer > 0

    def disable(self):
        self.timer = 0

    def start(self, num_balls_to_save=1, time=12, now=True, allow_multiple_saves=False):
        self.timer = time
        self.started.append(time)


@pytest.fixture
def rig(tmp_path, monkeypatch):
    def make(title, levels="", save=0):
        pm, r, game, d, clock, drawn = CO._setup(tmp_path, monkeypatch, title + levels, {"1_a.mode": MODE})
        cfg = dict(l.split(" = ", 1) for l in (title + levels).strip().splitlines())
        pm.load_cards(cfg)
        r = pm._runtime_class(CO._Mode)(game, r.pad_modes, cfg)
        game.ball_save = _Save(save)
        return types.SimpleNamespace(pm=pm, r=r, game=game, clock=clock, log=lambda: CO._log(tmp_path),
                                     tick=lambda s=0.1: (clock.__setitem__(0, clock[0] + s), r.mode_tick()))
    return make


def test_the_sums_are_jjps(rig):
    pm = rig("coop = on\n").pm
    assert dict(pm.AW_WORDS) == {a[0]: a[1] for a in MJ.AWARDS} and set(pm.CH_ABILITIES) == set(MJ.ABILITY_KEYS)
    assert pm.AW_ON == tuple(k for k, _w in MJ.parse_awards("on")[1])
    assert pm.CH_DEFAULT == tuple(MJ.CHARACTERS)
    for counts in ([3, 1], [2, 2], [0, 0], [0, 4, 4], [1, 1, 1, 1], [5]):
        got = pm.award_won(counts)
        assert (got and got[:2]) == MJ.award_won(counts)
    for v in ("on", "off", "", "points: Top dog, longest_ball", "nope"):
        bad, want = MJ.parse_awards(v)
        assert pm.parse_awards(v) == (None if bad else list(want))


def test_each_player_picks_a_character_at_the_first_ball(rig):
    t = rig(CHARS)
    t.r.evt_game_starting()
    t.r.evt_ball_starting()
    t.tick()
    title, rows, _rgb, left = t.r.blocks.menu_view()
    assert title == "PLAYER 1: MODES LAST LONGER" and rows[0] == ("THE CLOCK", True) and left == 20
    assert len(title) <= 32
    t.r.blocks.menu_down("rightInlane")
    assert t.r.blocks.menu_view()[0] == "PLAYER 1: MODES NEED FEWER SHOTS"
    assert t.r.blocks.menu_down("spinner")                      # the button that picks is kept from the game
    assert t.pm.character_of(0)[0] == "THE ACE" and t.r.blocks.menu is None
    t.tick()
    assert t.r.blocks.menu is None                              # asked once
    CO._turn(t.r, t.game, 2, t.clock)
    t.tick()
    assert [n for n, _on in t.r.blocks.menu_view()[1]] == ["THE CLOCK", "THE STAR", "THE GUARD"]
    t.tick(21)                                                  # nobody touches it: the one shown is taken
    assert t.pm.character_of(1)[0] == "THE CLOCK"


def test_launching_the_ball_takes_the_one_shown_and_one_player_is_not_asked(rig):
    t = rig(CHARS)
    del t.game.players[1]
    t.r.evt_game_starting()
    t.r.evt_ball_starting()
    t.tick()
    assert t.r.blocks.menu is None
    t.game.players.append(CO._Player())                          # player 2 joins while the ball waits
    t.tick()
    assert t.r.blocks.menu is not None
    t.r.valid_seen = True
    t.tick()
    assert t.r.blocks.menu is None and t.pm.character_of(0)[0] == "THE CLOCK"


def test_no_characters_outside_a_coop_game(rig):
    t = rig("coop = off\ncharacters = on\ncharacter_buttons = leftInlane rightInlane spinner\nawards = on\n")
    t.r.evt_game_starting()
    t.r.evt_ball_starting()
    t.tick()
    assert t.r.blocks.menu is None and t.pm.CARDS["awards"] == []


@pytest.mark.parametrize("ability,seconds,complete,save", [
    ("none", 20, 4, 0), ("more_time", 25, 4, 0), ("fewer_shots", 20, 3, 0), ("mode_save", 20, 4, 10)])
def test_an_ability_changes_our_modes(rig, ability, seconds, complete, save):
    t = rig("coop = on\ncharacters = on\ncharacter1 = Bob | %s | x\ncharacter_buttons = leftInlane rightInlane spinner\n"
            % ability)
    t.r.evt_game_starting()
    t.r.evt_ball_starting()
    t.pm.CARDS["pick"][0] = 0
    m = t.r.pad_modes[0]
    t.r.pad_levels(m)
    assert (m["seconds"], m["complete"], m["ball_save"]) == (seconds, complete, save)
    t.pm.CARDS["pick"][0] = -1
    t.r.pad_levels(m)
    assert (m["seconds"], m["complete"], m["ball_save"]) == (20, 4, 0)


def test_double_points_doubles_what_our_modes_award(rig):
    t = rig("coop = on\ncharacters = on\ncharacter1 = Bob | double_points\ncharacter_buttons = leftInlane rightInlane spinner\n")
    t.r.evt_game_starting()
    t.r.evt_ball_starting()
    t.pm.CARDS["pick"][0] = 0
    t.pm.pad_award(t.game, 1000)
    assert t.game.players[0].score == 2000
    t.game.current_player_index = 1
    t.pm.pad_award(t.game, 1000)
    assert t.game.players[1].score == 1000


@pytest.mark.parametrize("level,own,want", [("-3", 10, 5), ("+3", 10, 30), ("0", 10, 10), ("-3", 3, 0)])
def test_a_level_changes_the_games_own_ball_save_once_a_ball(rig, level, own, want):
    t = rig("coop = off\nhandicap = %s\n" % level, "handicap_ball_save = -5 -3 -1 5 10 20\n", own)
    t.r.evt_game_starting()
    t.r.evt_ball_starting()
    t.tick()
    t.tick()
    assert t.game.ball_save.timer == want


def test_a_game_with_no_ball_save_gets_one_for_a_plus_level_only(rig):
    t = rig("coop = off\nhandicap = +2\n", "handicap_ball_save = -5 -3 -1 5 10 20\n")
    t.r.evt_game_starting()
    t.r.evt_ball_starting()
    t.tick(5)
    assert t.game.ball_save.started == []                       # the ball still waits
    t.r.valid_seen = True
    t.tick()
    t.tick(2.5)
    assert t.game.ball_save.started == [10]
    t.tick(20)
    assert t.game.ball_save.started == [10]


def test_the_awards_follow_the_result_after_the_game(rig):
    t = rig("coop = on\nawards = points, modes_won: Best closer, modes_started, longest_ball\n")
    shown = []
    page = t.pm._page_class(CO._Mode)(t.game)
    page.pad_clear = lambda: None
    page.pad_show = lambda title, value, lines, *a, **k: shown.append((title, value, [x[0] for x in lines]))
    t.r.evt_game_starting()
    t.r.evt_ball_starting()
    t.clock[0] += 40
    t.pm.cards_count("modes_won", 0)
    t.pm.cards_count("modes_started", 0)
    t.game.players[0].score, t.game.players[1].score = 500, 9000
    CO._turn(t.r, t.game, 2, t.clock)
    t.pm.cards_count("modes_started", 1)
    t.clock[0] += 12
    t.r.evt_ball_ending()
    t.r.evt_game_ending()
    t.game.ball = 0
    for _ in range(300):
        t.clock[0] += 0.1
        page.co_tick(t.clock[0])
    seen = [s for i, s in enumerate(shown) if s not in shown[:i]]
    assert [s[:2] for s in seen[1:]] == [("MOST POINTS", "PLAYER 2"), ("BEST CLOSER", "PLAYER 1"),
                                         ("MOST MODES STARTED", "ALL PLAYERS"), ("LONGEST BALL (SEC)", "PLAYER 1")]
    assert seen[1][2] == ["9,000"] and seen[4][2] == ["40"]
    assert t.pm.CARDS["queue"] == []
    t.pm.CARDS["queue"] = [("X", "Y", [])]
    t.r.evt_game_starting()
    assert t.pm.CARDS["queue"] == [] and t.pm.CARDS["n_modes_won"] == [0] * 4


def test_a_one_player_game_has_no_awards(rig):
    t = rig("coop = on\nawards = on\n")
    t.pm.COOP["game"] = 1
    assert t.pm.award_cards([900], 1) == [] and t.pm.award_cards([900, 1], 2)
