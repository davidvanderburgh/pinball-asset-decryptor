"""PAD-1978: the auto-player that picks the shots for the balls on the playfield page.

On a fake clock and a fake three-ball game (test_ball_routes' Godzilla Pro tables and route file):
it plunges what the game serves, shoots every route, never the same shot twice running, misses
now and then so the balls drain, and sees the game through to its end.
"""
import os
import random
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from test_ball_routes import RIG, Clock, Feed, gz_routes, gz_tables  # noqa: E402,F401

pytestmark = pytest.mark.skipif(not os.path.isdir(RIG), reason="rig not present")

import autoplay  # noqa: E402
import balldrive  # noqa: E402
import ballpath  # noqa: E402


class Game(Feed):
    """A game of `balls` balls: it serves the first, and the next a second after one drains."""

    def __init__(self, clock, balls=3, trough=6):
        super().__init__(trough=trough)
        self.clock = clock
        self.left = balls
        self.due = None
        self.serve()

    def in_trough(self):
        if self.due is not None and self.clock.t >= self.due:
            self.due = None
            self.serve()
        return self.tr

    def serve(self):
        if self.left > 0:
            self.left -= 1
            self.eject()

    def drain(self):
        super().drain()
        if self.play == 0 and not self.lane:
            self.due = self.clock.t + 1.0


def driver(tables, lines, balls=3):
    routes, tb = gz_routes(tables)
    clock = Clock()
    game = Game(clock, balls=balls)
    d = balldrive.Driver(routes, tb["ids"], feed=game, log=lines.append, now=clock, sleep=clock.sleep)
    return d, clock, game


def test_parse_until():
    assert autoplay.parse_until("") == ("game", None)
    assert autoplay.parse_until("game") == ("game", None)
    assert autoplay.parse_until("12 shots") == ("shots", 12)
    assert autoplay.parse_until("1 shot") == ("shots", 1)
    assert autoplay.parse_until("90s") == ("secs", 90.0)
    assert autoplay.parse_until("2.5") == ("secs", 2.5)
    with pytest.raises(ValueError):
        autoplay.parse_until("forever")


def test_auto_plays_a_whole_game_and_stops(gz_tables, monkeypatch):
    monkeypatch.setenv("PAD_AUTO_SEED", "7")
    monkeypatch.setattr(autoplay, "MISS", 0.03)            # a long game: room for every shot
    lines = []
    d, clock, game = driver(gz_tables, lines)
    shots = []
    real = d.table.shoot
    d.table.shoot = lambda name, bid=None: shots.append(name) or real(name, bid)
    d.pump(0.5)
    t0 = clock.t
    assert d.step("auto") == 0, lines
    assert game.left == 0 and game.play == 0 and not game.lane and game.tr == 6
    summary = [ln for ln in lines if ln.startswith("auto: ") and "shots," in ln]
    assert summary and "3 missed, 3 plunged" in summary[0], summary
    assert set(shots) == set(d.table.r.routes)            # every shot played at least once
    assert all(a != b for a, b in zip(shots, shots[1:]))  # never the same one twice running
    assert clock.t - t0 < 1800                            # it saw the end, not the time cap
    assert not d.missing and d.presses > len(shots)


def test_auto_n_shots_then_stops_with_the_ball_still_in_play(gz_tables):
    lines = []
    d, _clock, game = driver(gz_tables, lines)
    d.pump(0.5)
    ap = autoplay.AutoPlayer(d.table, rng=random.Random(1), miss=0.0, now=d.now, log=lines.append)
    assert autoplay.run(ap, d.pump, autoplay.parse_until("5 shots"), now=d.now)
    d.settle()
    assert ap.shots == 5 and ap.misses == 0 and ap.plunges == 1
    assert game.play == 1


def test_auto_plays_every_flipper_ball_in_multiball(gz_tables):
    routes, tb = gz_routes(gz_tables)
    clock = Clock()
    table = ballpath.Table(routes, now=clock)
    for side in ("left", "right", "left"):
        table.add(side)
    ap = autoplay.AutoPlayer(table, rng=random.Random(3), miss=0.0, now=clock)
    shot = set()
    real = table.shoot
    table.shoot = lambda name, bid=None: shot.add(bid) or real(name, bid)
    while clock.t < 1000.0 + autoplay.AIM_S[1] + 0.1:
        ap.tick()
        clock.sleep(0.01)
        table.poll()
    assert shot == {b.id for b in table.balls}            # each of the three balls was played


def test_a_shot_from_the_other_flipper_is_picked_less_often(gz_tables):
    routes, _tb = gz_routes(gz_tables)
    ap = autoplay.AutoPlayer(ballpath.Table(routes), rng=random.Random(0))
    w = dict(ap.choices("left"))
    assert w["right_ramp"] > w["left_ramp"]               # right_ramp is shot from the left flipper
    ap.played["right_ramp"] = 2
    ap.last = "right_ramp"
    assert dict(ap.choices("left"))["right_ramp"] < w["left_ramp"]


def test_a_bad_until_fails_the_step(gz_tables):
    lines = []
    d, _clock, _game = driver(gz_tables, lines, balls=1)
    assert d.step("auto whenever") == 1
    assert any("auto: say game" in ln for ln in lines)


def test_a_choice_screen_waits_for_action(gz_tables, monkeypatch):
    """Godzilla's Kaiju Battle Select: after a drain the game serves no ball until Action is
    pressed. The rig's first auto game took that wait for game over (PAD-1978)."""
    monkeypatch.setattr(autoplay, "MISS", 0.03)
    lines = []
    d, clock, game = driver(gz_tables, lines)
    held = []

    def drain():                                       # served only once Action is pressed
        Game.drain(game)
        if game.due is not None:
            held.append(game.due)
            game.due = None
    game.drain = drain

    def wake():
        if held:
            held.clear()
            game.due = clock.t + 1.0
        return True
    d.wake = wake
    d.table.feed = game
    assert d.step("auto game") == 0
    summary = [ln for ln in lines if ln.startswith("auto: ") and "shots," in ln]
    assert summary and "3 missed" in summary[0] and "Action presses" in summary[0], summary
    assert sum(1 for ln in lines if ln == "auto: pressed Action (no ball yet)") >= 2
    assert game.left == 0


def test_the_action_button_is_found_by_name():
    sym = ballpath.spike2_sym
    ids = {sym("Start Button"): 36, sym("Tournament Start Button"): 37,
           sym("Left Flipper Button"): 60, sym("Action Button"): 34}
    assert balldrive.Driver(None, ids).launch_button() == 34      # Godzilla, Jaws
    ids = {sym("Start Button"): 36, sym("Launch Button"): 21}
    assert balldrive.Driver(None, ids).launch_button() == 21
    d = balldrive.Driver(None, {sym("Start Button"): 36})
    assert d.launch_button() is None and d.wake() is False         # no button: no wake
