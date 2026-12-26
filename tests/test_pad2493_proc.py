"""PAD-2493 on the P-ROC games (Rick and Morty, American Pinball, Dutch Pinball): modes picked from a list, a mode
that runs on after its ball or ends on an event, and the scoring shots lit. A stand-in game."""
import importlib.util
import os
import sys
import types

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MODES = os.path.join(ROOT, "tools", "spooky_emu", "modes")
SWITCHES = ["lane", "scoop", "sling", "left", "right", "fire", "ramp"]
SELECT = "starts_on = select\nselect_buttons = left right fire\nselect_hold = scoop\nstart = scoop ramp\nseconds = 20\n"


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


class _Leds:
    def __init__(self):
        self.on = {}

    def run_script(self, name, script, priority=0, repeat=False, blend=True):
        self.on[name] = "script " + script[0]["color"]

    def enable(self, name, priority=0, color=None):
        self.on[name] = "solid " + color

    def disable(self, name, priority=0):
        self.on.pop(name, None)


class _Game:
    display_width, display_height = 1280, 720

    def __init__(self):
        self.switches = [_Sw(n, i) for i, n in enumerate(SWITCHES)]
        self.players = [types.SimpleNamespace(score=0), types.SimpleNamespace(score=0)]
        self.current_player_index, self.ball, self.game_tilted, self.modes = 0, 1, False, []
        self.balls_per_game = 3
        self.trough = types.SimpleNamespace(num_balls_in_play=1)
        self.sound = types.SimpleNamespace(sounds={})
        self.leds = [types.SimpleNamespace(name=n) for n in ("Sling Arrow", "topLane", "other")]
        self.LEDs = _Leds()
        self.flippers_enabled = True

    def enable_flippers(self, on):
        self.flippers_enabled = on

    def current_player(self):
        return self.players[self.current_player_index]

    def score(self, points):
        self.current_player().score += points
        return points


@pytest.fixture
def rig(tmp_path, monkeypatch):
    made = []

    def make(*bodies):
        monkeypatch.setenv("PAD_MODES_LOG", str(tmp_path / "padmodes.log"))
        spec = importlib.util.spec_from_file_location("pad_padmodes_proc_t2493", os.path.join(MODES, "proc", "padmodes_proc.py"))
        pm = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(pm)
        d = tmp_path / "m"
        d.mkdir()
        (d / "title.cfg").write_text("game = rick_and_morty\n")
        for i, body in enumerate(bodies):
            (d / ("%d.mode" % i)).write_text("name = %s\nshots = sling\npoints = 1000\n" % "ABCD"[i] + body)
        game = _Game()
        modes, title = pm.load_modes(game, str(d))
        clock, balls = [1000.0], [1]
        monkeypatch.setattr(pm.time, "time", lambda: clock[0])
        monkeypatch.setattr(pm, "_balls_in_play", lambda g: balls[0])
        r = pm._runtime_class(_Mode)(game, modes, title)
        r.pad_draw = lambda timer_only=False: None
        r.evt_game_starting()
        r.evt_ball_starting()
        r.balls = balls
        r.running = lambda: [m["name"] for m in r.pad_modes if m["running"]]
        r.text = lambda: (tmp_path / "padmodes.log").read_text()

        def hit(name):
            sw = next(s for s in game.switches if s.name == name)
            swallowed = r.pad_menu_down(sw)
            if not swallowed:
                r.pad_switch(sw)
            return bool(swallowed)

        def wait(s):
            for _ in range(int(s * 10)):
                clock[0] += 0.1
                r.mode_tick()
        r.hit, r.wait = hit, wait
        made.append(r)
        return r
    yield make
    sys.modules.pop("pad_padmodes_proc_t2493", None)
    for r in made:
        assert "failed: Traceback" not in r.text(), r.text()


def test_two_modes_on_one_shot_open_a_list_and_the_pick_starts(rig):
    r = rig(SELECT, SELECT + "select_title = PICK ONE\n")
    r.hit("scoop")
    title, rows, _rgb, left = r.blocks.menu_view()
    assert (title, rows, left) == ("PICK ONE", (("A", True), ("B", False)), 9)
    r.wait(0.3)
    assert r.running() == [] and r.game.flippers_enabled is False
    assert r.hit("right")                     # held: the game does not see the flipper buttons
    r.hit("right"), r.hit("left")
    assert r.blocks.menu_view()[1][1][1]      # it wraps both ways
    assert r.hit("fire")
    assert r.running() == ["B"] and r.blocks.menu is None
    r.wait(0.3)
    assert r.game.flippers_enabled is True and [m["hits"] for m in r.pad_modes] == [0, 0]


def test_a_list_of_one_opens_and_time_picks_with_the_ball_free(rig):
    r = rig(SELECT)
    r.hit("ramp")
    assert r.blocks.menu_view()[3] == 10
    assert not r.hit("left")                  # the flippers still flip
    r.wait(9.5)
    assert r.running() == [] and r.game.flippers_enabled is True
    r.wait(0.7)
    assert r.running() == ["A"]


def test_the_list_waits_while_a_mode_runs_and_opens_on_the_next_hit(rig):
    r = rig(SELECT, "start = lane\nseconds = 5\n")
    r.hit("lane"), r.hit("ramp")
    assert r.blocks.menu is None and "not opened (B is running)" in r.text()
    r.wait(5.5)
    r.hit("ramp")
    assert r.blocks.menu is not None


@pytest.mark.parametrize("end", ["evt_ball_ending", "evt_tilt", "evt_game_ending"])
def test_the_list_closes_with_no_pick_when_the_ball_is_over(rig, end):
    r = rig(SELECT)
    r.hit("scoop")
    getattr(r, end)()
    assert r.blocks.menu is None and r.running() == [] and "nothing picked" in r.text()


def test_another_mode_starting_closes_the_list(rig):
    r = rig(SELECT, "start = lane\nseconds = 5\n")
    r.hit("ramp"), r.hit("lane")
    assert r.blocks.menu is None and r.running() == ["B"]


CLOCK = "start = lane\nseconds = 20\nends_on = clock\nlight_shots = #ff0000 solid\nshot_lamps = Sling_Arrow topLane\n" \
        "shot_lamp_color = #ff0000\nshot_lamp_pattern = solid\nlamps = topLane other\nlamp_color = #00ff00\n"


def test_a_mode_runs_on_into_the_players_next_ball_and_its_clock_ends_it(rig):
    r = rig(CLOCK, "start = lane\nseconds = 20\n")
    r.hit("lane"), r.wait(5)
    assert r.running() == ["A", "B"]
    r.evt_ball_ending()
    assert r.running() == ["A"] and r.game.LEDs.on == {} and r.shown is None
    r.wait(5)                                 # the bonus: the clock counts on
    r.evt_ball_starting()
    assert r.running() == ["A"] and r.shown is r.pad_modes[0] and "goes on in the new ball, 1" in r.text()
    assert r.game.LEDs.on["Sling Arrow"] == "solid ff0000"
    before = r.game.players[0].score
    r.hit("sling")
    assert r.game.players[0].score == before + 1000
    r.wait(10.5)
    assert r.running() == [] and r.game.LEDs.on == {} and "A: ended (time ran out)" in r.text()


def test_it_ends_between_balls_if_its_clock_runs_out_there(rig):
    r = rig(CLOCK)
    r.hit("lane"), r.evt_ball_ending(), r.wait(21)
    assert r.running() == []
    r.evt_ball_starting()
    assert r.running() == [] and r.game.LEDs.on == {}


def test_another_player_a_slam_tilt_or_the_games_end_ends_it(rig):
    r = rig(CLOCK)
    r.hit("lane"), r.evt_ball_ending()
    r.game.current_player_index = 1
    r.evt_ball_starting()
    assert r.running() == [] and "player 2 is up" in r.text()
    r.hit("lane"), r.evt_tilt(), r.evt_tilt_ball_ending()
    assert r.running() == ["A"]               # a tilt ends the ball, not the mode, as on Stern
    r.evt_game_ending()
    assert r.running() == []
    r.evt_ball_starting(), r.hit("lane"), r.evt_tilt(slam=True)
    assert r.running() == []


def test_a_mode_ends_on_its_event_and_does_not_start_again_on_it(rig):
    r = rig("start = lane\nstart_on = ball_saved\nseconds = 20\nends_on = event ball_saved\n")
    r.hit("lane"), r.evt_ball_saved()
    assert r.running() == [] and "ended (game event ball_saved)" in r.text()
    r.evt_ball_saved()
    assert r.running() == ["A"]
    r.evt_ball_ending()                       # the drain ends it too
    assert r.running() == []


def test_the_scoring_shots_have_a_colour_and_pattern_of_their_own(rig):
    r = rig(CLOCK.replace("shot_lamp_pattern = solid", "shot_lamp_pattern = blink") + "lamp_blink = 0\n")
    r.hit("lane")
    assert r.game.LEDs.on == {"Sling Arrow": "script ff0000", "topLane": "script ff0000", "other": "solid 00ff00"}
    r.wait(21)
    assert r.game.LEDs.on == {}
