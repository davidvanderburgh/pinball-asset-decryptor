"""PAD-2130: handicap and difficulty on the Spooky P-ROC runtime (padmodes_proc.py): the same arithmetic as
JJP's (mkjjpmodes.level_scale), each start scaled for the player up, and the operator's page (both flipper
buttons held 5 s in attract) that changes the levels and keeps them beside the game's settings."""
import importlib.util
import itertools
import os
import types

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROC = os.path.join(ROOT, "tools", "spooky_emu", "modes", "proc", "padmodes_proc.py")


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def mj():
    return _load("pad_mkjjpmodes_t2130p", os.path.join(ROOT, "tools", "jjp_emu", "mkjjpmodes.py"))


class _Sw:
    def __init__(self, name, number=0):
        self.name, self.number = name, number


class _Player:
    score = 0


class _Mode(object):
    Game, System = 2, 1

    def __init__(self, game, priority, mode_type=3):
        self.game, self.priority, self.mode_type = game, priority, mode_type
        self.handlers = []

    def add_switch_handler(self, name, event_type, delay, handler):
        self.handlers.append((name, event_type, handler))

    def mode_tick(self):
        return None


class _Queue(list):
    def add(self, mode):
        self.append(mode)


class _Game:
    def __init__(self):
        self.switches = [_Sw(n, i) for i, n in enumerate(
            ["leftInlane", "rightInlane", "slingRight", "spinner", "flipperLwL", "flipperLwR", "flipperUpR"])]
        self.player = _Player()
        self.game_tilted = False
        self.modes = _Queue()
        self.ball = 1
        self.current_player_index = 0
        self.sound = types.SimpleNamespace(sounds={}, play_voice=lambda k: None, play=lambda k: None)

    def current_player(self):
        return self.player if self.ball else None

    def score(self, points):
        self.player.score += points
        return points


def _setup(tmp_path, monkeypatch, title, modes):
    monkeypatch.setenv("PAD_MODES_LOG", str(tmp_path / "padmodes.log"))
    pm = _load("pad_padmodes_proc_t2130", PROC)
    game_dir = tmp_path / "game"
    (game_dir / "config").mkdir(parents=True, exist_ok=True)
    d = game_dir / "pad" / "modes"
    d.mkdir(parents=True, exist_ok=True)
    (d / "title.cfg").write_text("game = rick_and_morty\n" + title)
    for fn, text in modes.items():
        (d / fn).write_text(text)
    game = _Game()
    ms, t = pm.load_modes(game, str(d))
    pm.load_levels(t, str(d))
    monkeypatch.setattr(pm, "panel_layer", lambda g, m, secs, scr=None: ("panel", m["title"], scr))
    clock = [1000.0]
    monkeypatch.setattr(pm.time, "time", lambda: clock[0])
    r = pm._runtime_class(_Mode)(game, ms, t)
    r.evt_game_starting()
    r.evt_ball_starting()
    return pm, r, game, d, clock


MODE = "name = A\nstart = leftInlane\nshots = slingRight\nseconds = 20\ncomplete = 5\nball_save = 10\n"


def test_arithmetic_matches_jjp(mj):
    pm = _load("pad_padmodes_proc_t2130a", PROC)
    assert pm.HC_TIME == tuple(mj.HANDICAP_TIME) and pm.DF_TIME == tuple(mj.DIFFICULTY_TIME)
    assert pm.DF_KEYS == tuple(mj.DIFFICULTY_KEYS) and pm.DF_NAMES == tuple(mj.DIFFICULTY_NAMES)
    for n, h, d, c in itertools.product([0, 1, 2, 3, 5, 7, 20, 45, 120, 999], range(-3, 4), range(5), (False, True)):
        assert pm.level_scale(n, h, d, c) == mj.level_scale(n, h, d, c)
    for v in ("", "off", "on", "1", "2 -1", "+3 0 0 -3", "4", "1 2 3 4 5", "x"):
        bad, got = mj.parse_handicap(v)
        assert pm.parse_handicap(v) == (None if bad else (got[0], got[1]))
    for v in ("", "off", "on", "easy", "Extra Hard", "very_easy", "nope"):
        bad, got = mj.parse_difficulty(v)
        assert pm.parse_difficulty(v) == (None if bad else (got[0], got[1]))


def test_start_scaled_for_the_player_up(tmp_path, monkeypatch):
    pm, r, game, d, clock = _setup(tmp_path, monkeypatch, "handicap = 2 0 -3\ndifficulty = easy\n",
                                   {"1_a.mode": MODE, "2_b.mode": MODE.replace("= A", "= B").replace(
                                       "leftInlane", "rightInlane") + "use_handicap = no\n"})
    a, b = r.pad_modes
    r.pad_switch(_Sw("leftInlane"))
    assert a["running"] and (a["seconds"], a["complete"], a["ball_save"]) == (26, 4, 13) and a["left"] == 26.0
    r.pad_switch(_Sw("rightInlane"))
    assert b["running"] and (b["seconds"], b["complete"], b["ball_save"]) == (20, 5, 10)
    log = (tmp_path / "padmodes.log").read_text()
    assert ('"A": player 1 handicap +2, difficulty Easy: 26 s (20), shots to finish 4 (5), starts 1 (1), '
            'ball save 13 s (10), multiball save 13 s (10)') in log
    r.pad_stop(a, "test")
    game.current_player_index = 2                  # player 3: -3 on Easy
    r.pad_switch(_Sw("leftInlane"))
    assert (a["seconds"], a["complete"]) == (15, 6)
    r.pad_stop(a, "test")
    game.current_player_index = 1                  # player 2: 0 on Easy
    r.pad_switch(_Sw("leftInlane"))
    assert (a["seconds"], a["complete"]) == (22, 5)


def test_off_by_default_and_start_count(tmp_path, monkeypatch):
    pm, r, game, d, clock = _setup(tmp_path, monkeypatch, "", {"1_a.mode": MODE})
    r.pad_switch(_Sw("leftInlane"))
    assert (r.pad_modes[0]["seconds"], r.pad_modes[0]["complete"]) == (20, 5)
    assert not pm.LEVELS["hc_on"] and not pm.LEVELS["df_on"] and "page" not in pm._state
    pm, r, game, d, clock = _setup(tmp_path, monkeypatch, "handicap = -3\n",
                                   {"1_a.mode": MODE + "start_count = 2\n"})
    a = r.pad_modes[0]
    assert r.pad_need(a) == 3                        # 2 x 130% for a -3 player
    r.pad_switch(_Sw("leftInlane"))
    r.pad_switch(_Sw("leftInlane"))
    assert not a["running"]
    r.pad_switch(_Sw("leftInlane"))
    assert a["running"]


def _press(page, name, on):
    for n, ev, h in page.handlers:
        if n == name and ev == ("active" if on else "inactive"):
            return h(_Sw(name))


def test_settings_page(tmp_path, monkeypatch):
    pm, r, game, d, clock = _setup(tmp_path, monkeypatch, "handicap = 1 2\ndifficulty = easy\n", {"1_a.mode": MODE})
    game.ball = 0                                  # attract
    page = pm._page_class(_Mode)(game)
    assert page in game.modes and page.mode_type == _Mode.System
    assert (page.left, page.right) == ("flipperLwL", "flipperLwR")
    _press(page, "flipperLwL", True)
    _press(page, "flipperLwR", True)
    page.mode_tick()
    clock[0] += 4.9
    page.mode_tick()
    assert not page.open
    clock[0] += 0.2
    page.mode_tick()
    assert page.open and page.layer[1] == "PLAYER 1 HANDICAP  (1 of 5)" and page.layer[2][1] == "+1"
    assert _press(page, "flipperLwL", False) is True and _press(page, "flipperLwR", False) is True
    assert page.open                               # letting go of the opening hold changes nothing
    _press(page, "flipperLwR", True)
    _press(page, "flipperLwR", False)              # right: player 1 +1 -> +2
    assert pm.LEVELS["hc"][0] == 2 and page.layer[2][1] == "+2"
    for _ in range(4):                             # left x4: to the difficulty row
        _press(page, "flipperLwL", True)
        _press(page, "flipperLwL", False)
    assert page.layer[1] == "CUSTOM MODE DIFFICULTY  (5 of 5)" and page.layer[2][1] == "Easy"
    _press(page, "flipperLwR", True)
    _press(page, "flipperLwR", False)              # Easy -> Medium
    _press(page, "flipperLwL", True)
    _press(page, "flipperLwR", True)
    _press(page, "flipperLwL", False)
    assert page.open
    _press(page, "flipperLwR", False)              # both: save and close
    assert not page.open and page.layer is None
    saved = (d.parent.parent / "config" / "pad_settings.cfg").read_text()
    assert "hcap1 = 2\nhcap2 = 2\n" in saved and "difficulty = medium" in saved
    pm.load_levels(pm.parse((d / "title.cfg").read_text()), str(d))   # the next boot reads them back
    assert pm.LEVELS["hc"] == [2, 2, 0, 0] and pm.LEVELS["df"] == 2
    log = (tmp_path / "padmodes.log").read_text()
    assert "settings page: OPEN" in log and "settings page: CLOSED (both flippers), saved to" in log


def test_page_idle_closes_and_not_in_a_game(tmp_path, monkeypatch):
    pm, r, game, d, clock = _setup(tmp_path, monkeypatch, "difficulty = on\n", {"1_a.mode": MODE})
    page = pm._page_class(_Mode)(game)             # a game is on (ball 1): holding does nothing
    _press(page, "flipperLwL", True)
    _press(page, "flipperLwR", True)
    page.mode_tick()
    clock[0] += 6
    page.mode_tick()
    assert not page.open
    game.ball = 0
    page.mode_tick()
    clock[0] += 5
    page.mode_tick()
    assert page.open and page.layer[1] == "CUSTOM MODE DIFFICULTY  (1 of 1)"
    _press(page, "flipperLwL", False)
    _press(page, "flipperLwR", False)
    clock[0] += 19
    page.mode_tick()
    assert page.open
    clock[0] += 1
    page.mode_tick()
    assert not page.open and "CLOSED (20 s with no press)" in (tmp_path / "padmodes.log").read_text()


def test_mode_key_and_join_makes_the_page():
    src = open(PROC, encoding="utf-8").read()
    assert 'cfg.get("use_handicap")' in src and "load_levels(title, mode_dir or MODE_DIR)" in src
    assert '_state["page"] = make_page(game)' in src and "self.pad_levels(m)" in src


# ------------------------------------------------------------------ the check (mkspkmodes)
def test_the_check_takes_the_levels_where_the_runtime_runs_them():
    mk = _load("pad_mkspkmodes_t2130p", os.path.join(ROOT, "tools", "spooky_emu", "modes", "mkspkmodes.py"))
    proc = {"engine": "proc", "title": "Rick and Morty"}
    assert mk.TITLE_KEYS["handicap"] == "handicap" and mk.TITLE_KEYS["difficulty"] == "difficulty"
    assert mk.KEYS["use_handicap"] == ("yes", "no")
    for eng in ("proc", "unity", "godot", "pinheck", "freewpc"):     # every Spooky runtime runs them now
        port = {"engine": eng, "title": "Alice"}
        for k, v in (("handicap", "1 2"), ("difficulty", "easy"), ("use_handicap", "no"),
                     ("handicap", "off"), ("difficulty", "off"), ("use_handicap", "yes")):
            assert mk._not_here(k, port, v) is None, (eng, k)
    assert mk.check_value("handicap", "1 2", proc) is None and mk.check_value("handicap", "9", proc)
    assert mk.check_value("difficulty", "hard", proc) is None and mk.check_value("difficulty", "huge", proc)
