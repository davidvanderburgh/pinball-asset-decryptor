"""PAD-2367: a mode's own places for its panel and texts, multiball_until and start_at on the P-ROC games
(Rick and Morty, Alice Cooper, Houdini; The Big Lebowski's own display) with a stand-in game."""
import importlib.util
import os
import sys
import types

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MODES = os.path.join(ROOT, "tools", "spooky_emu", "modes")


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class _Sw:
    def __init__(self, name, number):
        self.name, self.number = name, number


class _Mode(object):
    Game = 2

    def __init__(self, game, priority, mode_type=3):
        self.game, self.handlers = game, []

    def add_switch_handler(self, name, event_type, delay, handler):
        self.handlers.append(name)

    def mode_tick(self):
        return None


class _Game:
    display_width, display_height = 1280, 720

    def __init__(self):
        self.switches = [_Sw(n, i) for i, n in enumerate(["lane", "scoop", "sling"])]
        self.players = [types.SimpleNamespace(score=0), types.SimpleNamespace(score=0)]
        self.current_player_index, self.ball, self.game_tilted, self.modes = 0, 1, False, []
        self.balls_in_play = 1
        self.trough = types.SimpleNamespace(num_balls_in_play=1)
        self.sound = types.SimpleNamespace(sounds={})

    def current_player(self):
        return self.players[self.current_player_index]

    def score(self, points):
        self.current_player().score += points
        return points


def _rt(tmp_path, monkeypatch, body):
    monkeypatch.setenv("PAD_MODES_LOG", str(tmp_path / "padmodes.log"))
    pm = _load("pad_padmodes_proc_t2367", os.path.join(MODES, "proc", "padmodes_proc.py"))
    d = tmp_path / "m"
    d.mkdir()
    (d / "title.cfg").write_text("game = rick_and_morty\n")
    (d / "1_a.mode").write_text("name = A\nshots = sling\npoints = 1000\n" + body)
    game = _Game()
    modes, title = pm.load_modes(game, str(d))
    monkeypatch.setattr(pm, "panel_layer", lambda g, m, secs, scr=None: None)
    clock, balls = [1000.0], [1]
    monkeypatch.setattr(pm.time, "time", lambda: clock[0])
    monkeypatch.setattr(pm, "_balls_in_play", lambda g: balls[0])
    r = pm._runtime_class(_Mode)(game, modes, title)
    r.evt_game_starting()
    r.evt_ball_starting()
    r.clock, r.balls, r.a = clock, balls, r.pad_modes[0]
    r.text = lambda: (tmp_path / "padmodes.log").read_text()
    return r


def _hit(r, name):
    r.pad_switch(_Sw(name, 0))


# ------------------------------------------------------------------------------------------------ start_at
def test_an_earned_start_waits_for_a_ball_on_its_switch(tmp_path, monkeypatch):
    r = _rt(tmp_path, monkeypatch, "start = lane\nstart_count = 2\nstart_at = scoop\n")
    assert "scoop" in r.handlers                                # named by start_at alone: still listened to
    _hit(r, "scoop")
    _hit(r, "lane")
    assert not r.a["pending"] and not r.a["running"]
    _hit(r, "lane")
    assert r.a["pending"] and not r.a["running"] and "waits for a ball on scoop" in r.text()
    _hit(r, "lane")                                             # earned already: no more counting
    r.evt_ball_starting()                                       # the end of a ball keeps it
    _hit(r, "scoop")
    assert r.a["running"] and not r.a["pending"] and "a ball on scoop - it starts here" in r.text()


def test_a_start_that_counts_on_its_own_switch_waits_for_the_next_hit(tmp_path, monkeypatch):
    r = _rt(tmp_path, monkeypatch, "start = scoop\nstart_at = scoop\n")
    _hit(r, "scoop")
    assert r.a["pending"] and not r.a["running"]
    _hit(r, "scoop")
    assert r.a["running"]


def test_only_the_player_who_earned_it_starts_it(tmp_path, monkeypatch):
    r = _rt(tmp_path, monkeypatch, "start = lane\nstart_at = scoop\n")
    _hit(r, "lane")
    r.game.current_player_index = 1
    _hit(r, "scoop")
    assert not r.a["running"] and not r.a["pending"]
    assert "dropped: player 1 earned it, player 2 is up" in r.text()


def test_a_new_game_forgets_an_earned_start(tmp_path, monkeypatch):
    r = _rt(tmp_path, monkeypatch, "start = lane\nstart_at = scoop\n")
    _hit(r, "lane")
    r.evt_game_starting()
    r.evt_ball_starting()
    _hit(r, "scoop")
    assert not r.a["running"]


def test_without_start_at_it_starts_at_once(tmp_path, monkeypatch):
    r = _rt(tmp_path, monkeypatch, "start = lane\n")
    _hit(r, "lane")
    assert r.a["running"]


# ------------------------------------------------------------------------------------------------ multiball_until
def _multiball(r, came=True):
    r.a.update(mb_served=True, mb_seen=False, mb_at=r.clock[0], mb_save=0, one_since=0.0)
    if came:
        r.balls[0] = 2
        r.pad_balls_tick(r.a, r.clock[0])
        r.clock[0] += 5
        r.balls[0] = 1
    for _ in range(30):
        r.clock[0] += 1
        if r.a["running"]:
            r.pad_balls_tick(r.a, r.clock[0])


@pytest.mark.parametrize("came,said", [
    (True, "one ball left: it plays on to the last ball (multiball_until = last_ball)"),
    (False, "FAULT - no second ball was served; it plays on with one ball (multiball_until = last_ball)")])
def test_last_ball_plays_on_and_says_so_once(tmp_path, monkeypatch, came, said):
    r = _rt(tmp_path, monkeypatch, "start = lane\nmultiball_until = last_ball\n")
    _hit(r, "lane")
    _multiball(r, came)
    assert r.a["running"] and r.text().count(said) == 1


@pytest.mark.parametrize("line", ["", "multiball_until = one_ball\n"])
@pytest.mark.parametrize("came,said", [(True, "one ball left"), (False, "the multiball's balls never came")])
def test_one_ball_ends_it_as_before(tmp_path, monkeypatch, line, came, said):
    r = _rt(tmp_path, monkeypatch, "start = lane\n" + line)
    _hit(r, "lane")
    _multiball(r, came)
    assert not r.a["running"] and said in r.text()


# ------------------------------------------------------------------------------------------------ the panel
class _Font:
    """Letters size wide per two characters, a line as tall as the size."""
    name = "f"

    def draw(self, frame, text, x, y, color, _bg, font_size=0):
        frame.texts[text] = (x, y, font_size)


@pytest.fixture
def draw(tmp_path, monkeypatch):
    pm = _load("pad_padmodes_proc_t2367d", os.path.join(MODES, "proc", "padmodes_proc.py"))

    class Frame:
        def __init__(self, w, h):
            self.w, self.h, self.texts = w, h, {}

        def fill_rect(self, *a):
            pass

    class FrameLayer:
        def __init__(self, opaque, frame):
            self.frame = frame

        def set_target_position(self, x, y):
            self.at = (x, y)

    dmd = types.ModuleType("procgame.dmd")
    dmd.Frame, dmd.FrameLayer = Frame, FrameLayer
    dm = types.ModuleType("procgame.dmd.sdl2_displaymanager")
    dm.sdl2_DisplayManager = types.SimpleNamespace(inst=lambda: types.SimpleNamespace(
        font_get_size=lambda text, name, size: (len(text) * size // 2, size)))
    pg = types.ModuleType("procgame")
    pg.dmd, dmd.sdl2_displaymanager = dmd, dm
    for n, m in (("procgame", pg), ("procgame.dmd", dmd), ("procgame.dmd.sdl2_displaymanager", dm)):
        monkeypatch.setitem(sys.modules, n, m)
    monkeypatch.setattr(pm, "_font", lambda game, name: _Font())
    monkeypatch.setattr(pm.AV, "USE", None)      # padapiav is shared: another platform's test leaves its display there

    def go(cfg, scr=None):
        m = {"cfg": cfg, "title": "RUSH", "total": 5000}
        return pm.panel_layer(_Game(), m, 30, scr)
    go.pm = pm
    return go


def test_an_unplaced_panel_is_where_it_was(draw):
    la = draw({})
    assert la.at == (int(1280 * 0.22), int(720 * 0.36)) and (la.frame.w, la.frame.h) == (716, 194)
    assert la.frame.texts["RUSH"][2] == int(194 * 0.45 * 0.78)


def test_panel_at_moves_and_sizes_the_panel(draw):
    la = draw({"panel_at": "50 10 40 20", "panel": "bottom"})
    assert la.at == (640, 72) and (la.frame.w, la.frame.h) == (512, 144)


def test_a_text_fills_its_own_box_and_never_passes_its_width(draw):
    la = draw({"panel_at": "0 0 100 100", "title_at": "50 50 50 10", "value_at": "0 0 5 50"})
    x, y, size = la.frame.texts["RUSH"]
    assert size == 72 and x == 640 + (640 - 144) // 2 and y == 360
    x, y, size = la.frame.texts["5,000"]
    assert 5 * size // 2 <= 64 and size >= 20


def test_a_blocks_mode_s_lines_go_over_a_panel_low_on_the_screen(draw):
    la = draw({"panel_at": "10 80 50 18"}, (True, None, {0: ("GO", 0xffffff)}))
    assert la.at[1] + la.frame.h <= 720 and la.frame.texts["GO"][1] < la.frame.texts["RUSH"][1]


def test_alice_cooper_places_text_in_its_player(draw):
    pm, sent = draw.pm, {}
    tcp = types.SimpleNamespace(append_text=lambda n, x, y, d, t, size, *a, **k: sent.__setitem__(n, (x, y, size)),
                                remove_text=lambda *a, **k: None)
    pm.unity_clear = lambda t: None
    m = {"cfg": {}, "title": "RUSH", "total": 5000}
    pm.unity_panel(tcp, m, 30)
    assert sent["pad_title"] == (342, 160, 10) and sent["pad_timer"] == (342, 222, 7)
    m["cfg"] = {"panel_at": "0 0 50 50", "title_at": "0 0 100 50"}
    pm.unity_panel(tcp, m, 30)
    x, y, size = sent["pad_title"]
    assert x == 171 and size > 10 and y >= 0 and sent["pad_value"][1] > y
    m["cfg"] = {"panel_at": "4 56 40 38", "title_at": "5 10 90 60"}      # measured: size 10 is 30 high, 239 wide for 9 letters
    for m["title"], wide in (("SPEED RUN", 2.66), ("BOXES", 2.84)):
        pm.unity_panel(tcp, m, 30)
        x, y, size = sent["pad_title"]
        half = size * wide * len(m["title"]) / 2
        assert 40 <= x - half and x + half <= 27 + 273 and 229 <= y - 1.8 * size and y + 1.2 * size <= 318


def test_lebowski_picks_the_font_nearest_the_box(tmp_path, monkeypatch):
    pmd = _load("pad_padmodes_dp_t2367", os.path.join(ROOT, "tools", "proc_modes", "padmodes_dp.py"))
    made = []

    class TextLayer:
        def __init__(self, x, y, font, justify):
            self.x, self.y, self.font, self.text = x, y, font, None
            made.append(self)

        def set_text(self, t):
            self.text = t

    dp = types.ModuleType("dp")
    dp.TextLayer, dp.GroupedLayer = TextLayer, lambda w, h, layers: layers
    monkeypatch.setitem(sys.modules, "dp", dp)
    monkeypatch.setattr(pmd, "_font_ink", lambda n: (0, pmd._font_height(n)))
    monkeypatch.setattr(pmd, "_font", lambda rt, n: types.SimpleNamespace(
        name=n, size=lambda t: (len(t) * pmd._font_height(n) // 2, pmd._font_height(n))))
    monkeypatch.setattr(pmd, "_pm", lambda: _load("pad_padmodes_proc_t2367l", os.path.join(MODES, "proc", "padmodes_proc.py")))
    names = ["10px_a_white", "19px_a_white", "40px_a_white", "19px_b_yellow"]
    m = {"cfg": {"panel_at": "0 0 50 50", "title_at": "0 0 100 45"}, "title": "Rush", "total": 5000}
    got = dict((la.text, la) for la in pmd.dp_placed(None, m, 30, names, "19px_a_white", "10px_a_white", 256, 192))
    assert set(got) == {"RUSH", "5,000", "30"}
    assert got["RUSH"].font.name == "40px_a_white" and got["RUSH"].x == 64
    m["cfg"] = {"panel_at": "50 0 50 100"}                       # the panel only: the two lines, in its box
    got = dict((la.text, la) for la in pmd.dp_placed(None, m, 30, names, "19px_a_white", "10px_a_white", 256, 192))
    assert set(got) == {"RUSH", "5,000   30"} and got["RUSH"].x == 192


# ------------------------------------------------------------------------------------------------ the check
@pytest.fixture(scope="module")
def mk():
    return _load("pad_mkspkmodes_t2367", os.path.join(MODES, "mkspkmodes.py"))


LINES = "panel_at = 10 10 50 30\ntitle_at = 0 0 100 40\nvalue_at = 0 40 100 30\ntimer_at = 0 70 100 30\n"


def test_the_check_takes_the_new_keys_and_their_values(mk, tmp_path):
    port = mk.load_port("rick_and_morty-2022.09.02")
    (tmp_path / "title.cfg").write_text("game = rick_and_morty\n")
    f = tmp_path / "1_a.mode"
    good = ("name = A\nstart = leftInlane\nshots = slingRight\npoints = 1000\nmultiball = 2 10\n" + LINES +
            "multiball_until = last_ball\nstart_at = rightInlane\n")
    f.write_text(good)
    assert mk.check_modes(str(tmp_path), port)[1] == []
    f.write_text(good.replace("10 10 50 30", "10 10 50").replace("last_ball", "never").replace("rightInlane", "nope"))
    bad = " ".join(mk.check_modes(str(tmp_path), port)[1])
    assert "panel_at" in bad and "multiball_until" in bad and "nope" in bad


# ------------------------------------------------------------------------------------------------ start_all, its board
def _wiz(tmp_path, monkeypatch, body, running):
    """_rt with the game's running modes in the list *running*; r.tick() is a second of the ball."""
    r = _rt(tmp_path, monkeypatch, body)
    monkeypatch.setitem(type(r).pad_rules.__globals__, "_running_modes", lambda g, ours=None: list(running))

    def tick():
        r.clock[0] += 1
        r.pad_rules(r.clock[0])
        r.pad_draw()
    r.tick = tick
    r.tick()
    return r


def _play(r, running, name):
    running.append(name)
    r.tick()
    running.remove(name)
    r.tick()


def test_start_all_starts_after_the_last_of_the_games_modes(tmp_path, monkeypatch):
    on = []
    r = _wiz(tmp_path, monkeypatch, "start_all = MeeseeksBox AdventureRoy\n", on)
    _play(r, on, "MeeseeksBox")
    _play(r, on, "MeeseeksBox")                                  # the same one again counts once
    assert not r.a["running"] and "MeeseeksBox".lower() + " - 1 of 2" in r.text().lower()
    _play(r, on, "AdventureRoy")
    assert r.a["running"] and r.pad_all_got(r.a) == 0            # and the next one starts from none


def test_start_all_count_and_a_set_for_each_player(tmp_path, monkeypatch):
    on = []
    r = _wiz(tmp_path, monkeypatch, "start_all = MeeseeksBox AdventureRoy Bushworld\nstart_all_count = 2\n", on)
    _play(r, on, "MeeseeksBox")
    r.game.current_player_index = 1
    r.evt_ball_starting()
    r.tick()
    _play(r, on, "AdventureRoy")
    assert not r.a["running"]                                    # one each
    r.game.current_player_index = 0
    r.evt_ball_starting()
    r.tick()
    _play(r, on, "Bushworld")
    assert r.a["running"]


def test_a_mode_that_runs_as_the_ball_starts_counts_and_a_new_game_forgets(tmp_path, monkeypatch):
    on = ["MeeseeksBox"]
    r = _wiz(tmp_path, monkeypatch, "start_all = MeeseeksBox AdventureRoy\n", on)
    r.tick()
    assert r.pad_all_got(r.a) == 1
    r.evt_game_starting()
    assert r.pad_all_got(r.a) == 0


def test_the_progress_board_shows_when_a_game_mode_ends(tmp_path, monkeypatch):
    on, drawn = [], []
    r = _wiz(tmp_path, monkeypatch, "start_all = MeeseeksBox AdventureRoy\nprogress_seconds = 4\n"
             "progress = MeeseeksBox lit.png grey.png 0 0 50 50\nprogress = AdventureRoy lit2.png grey2.png\n", on)
    monkeypatch.setattr(type(r), "pad_board_layer", lambda self, m: drawn.append(m["name"]) or "board")
    on.append("MeeseeksBox")
    r.tick()
    assert not drawn                                             # not over the game's own mode
    on.remove("MeeseeksBox")
    r.tick()
    r.tick()
    assert drawn and r.layer == "board"
    for _ in range(5):
        r.tick()
    assert r.layer is None                                       # gone after its seconds
    r.evt_ball_starting()                                        # and back at the player's next ball
    r.tick()
    assert r.layer == "board"


# ------------------------------------------------------------------------------------------------ setting rows
def test_setting_rows_are_read_changed_and_kept(tmp_path, monkeypatch):
    row = "setting = Speed | HOW FAST | Slow, Normal, Fast | Normal | How fast it runs\nsetting = n | BALLS | 1-9 by 2 | 5\n"
    r = _rt(tmp_path, monkeypatch, "start = lane\n" + row)
    g = type(r).pad_rules.__globals__
    m = r.a
    g["load_settings"]({}, r.pad_modes)
    assert (g["setting_value"](m, "Speed"), g["setting_value"](m, "n"), g["setting_value"](m, "x")) == (1, 5, 0)
    rows = {x[0]: x for x in g["setting_rows"]()}
    assert rows["HOW FAST"][1] == ["Slow", "Normal", "Fast"] and g["setting_help"]("HOW FAST") == "How fast it runs"
    rows["HOW FAST"][3](2)
    assert g["setting_value"](m, "Speed") == 2
    path = tmp_path / "settings.txt"
    path.write_text("set.1_a.Speed = 0\nset.1_a.n = 4\n")
    monkeypatch.setitem(g["LEVELS"], "path", str(path))
    g["load_settings"]({}, r.pad_modes)
    assert (g["setting_value"](m, "Speed"), g["setting_value"](m, "n")) == (0, 9)
