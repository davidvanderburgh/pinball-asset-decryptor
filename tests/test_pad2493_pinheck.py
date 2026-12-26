"""PAD-2493 on the pinHeck games (Jetsons, Domino's, Rob Zombie): the list of modes to pick from, what ends a mode
and the lit scoring shots, run in the prebuilt runtime on test_pad2367_runtimes.py's Jetsons."""
import importlib.util
import os

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
R, L, PICK = 1 << 3, 1 << 4, 1 << 2


def _load(name, *p):
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, *p))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


@pytest.fixture(scope="module")
def heck():
    return _load("pad2493_t2367", "tests", "test_pad2367_runtimes.py").Heck()


def _mode(n, **kw):
    return dict(dict(file="%d_m.mode" % n, name="M%d" % n, title="MODE %d" % n, start="switch_20", shots="switch_10",
                     points="1000", seconds="30"), **kw)


def _press(g, bit):
    a = g.t["cabinet"]
    g.set8(a, bit)
    g.tick(30)
    g.set8(a, 0)
    g.tick(30)


def _lamp(g, n):
    return g.get8(g.t["lamp_ram"] + n)


def _drain(g):
    g.set8(g.t["ball_active"], 0)
    g.tick(5)


def test_the_list_moves_with_the_flippers_and_launch_picks(heck):
    g = heck.game(_mode(1, starts_on="select"), _mode(2, starts_on="select", select_title="PICK A SHOW"),
                  _mode(3, starts_on="select", start="switch_20", start_count="2"))
    heck.t._ball(g)
    g.switch(20)
    assert "mode list: open, modes 2" in g.log and "STARTED" not in g.log
    texts = [s for _l, _x, s in g.texts]
    assert "PICK A SHOW" in texts and "< MODE 1 >  10" in texts and "FLIPPERS MOVE  LAUNCH PICKS" in texts
    _press(g, R)
    _press(g, R)
    _press(g, L)                                            # 1 -> 2 -> 1 -> round to 2
    g.tick(120)
    assert any(s.startswith("< MODE 2 >") for _l, _x, s in g.texts)
    _press(g, PICK)
    assert "2_m: picked from the mode list (the launch button)" in g.log and "2_m: STARTED" in g.log
    assert "1_m: STARTED" not in g.log
    g.switch(20)                                            # while a mode of ours runs: no second list
    assert "mode list: not opened, a mode of ours is running" in g.log


def test_the_time_picks_and_the_balls_end_closes_the_list(heck):
    g = heck.game(_mode(1, starts_on="select"))
    heck.t._ball(g)
    g.switch(20)
    assert g.get32(g.LOG + 16) == 1                         # the text layer is up
    _drain(g)
    assert "mode list: closed, nothing picked (the ball is over)" in g.log and g.get32(g.LOG + 16) == 0
    g.new_ball(2)
    g.switch(20)
    g.tick(9800)
    assert "STARTED" not in g.log
    g.tick(300)
    assert "1_m: picked from the mode list (the time ran out)" in g.log and "1_m: STARTED" in g.log


def test_two_modes_that_read_the_same_show_their_names(heck):
    g = heck.game(_mode(1, title="SAME", starts_on="select"), _mode(2, title="SAME", starts_on="select"))
    heck.t._ball(g)
    g.switch(20)
    assert any(s.startswith("< M1 >") for _l, _x, s in g.texts)


def test_a_mode_on_its_clock_runs_on_into_the_next_ball(heck):
    g = heck.game(_mode(1, ends_on="clock", lamps="lamp_3", lamp_pattern="solid"), _mode(2, start="switch_40"))
    heck.t._ball(g)
    g.switch(20)
    g.switch(40)
    _drain(g)
    assert "1_m: runs on after the ball, seconds left 30" in g.log and "1_m: ended" not in g.log
    assert "2_m: ended (the ball ended)" in g.log
    assert g.get32(g.LOG + 16) == 0
    g.set8(g.t["lamp_ram"] + 3, 5)
    g.tick(5000)
    assert _lamp(g, 3) == 5                                 # between the balls the lamp is the game's
    s = g.score
    g.switch(10)
    assert g.score == s
    g.new_ball(2)
    assert "1_m: goes on in the new ball, seconds left 25" in g.log and _lamp(g, 3) == 8
    g.switch(10)
    assert g.score == s + 1000 and g.log.count("1_m: STARTED") == 1
    g.tick(26000)
    assert "1_m: ended (time ran out)" in g.log


def test_a_mode_that_runs_on_ends_for_another_player_and_between_balls(heck):
    g = heck.game(_mode(1, ends_on="clock"))
    heck.t._ball(g)
    g.switch(20)
    _drain(g)
    g.set8(g.t["player"], 2)
    g.set8(g.t["ball_active"], 1)
    g.tick(5)
    assert "1_m: ended (another player is up)" in g.log
    g = heck.game(_mode(1, ends_on="clock", seconds="5"))
    heck.t._ball(g)
    g.switch(20)
    _drain(g)
    g.tick(5100)
    assert "1_m: ended (time ran out)" in g.log
    g.new_ball(2)
    assert "goes on" not in g.log


def test_an_event_ends_the_mode_that_waits_for_it(heck):
    g = heck.game(_mode(1, ends_on="event extra_ball", start_on="extra_ball"), _mode(2, start="switch_40"))
    heck.t._ball(g)
    g.switch(20)
    g.switch(40)
    g.set8(g.t["extra_balls"], 1)
    g.tick(5)
    assert "1_m: ended (its end event)" in g.log and "2_m: ended" not in g.log
    assert g.log.count("1_m: STARTED") == 1                 # the event that ended it does not start it


def test_the_scoring_shots_are_lit_apart_from_the_modes_lamps(heck):
    g = heck.game(_mode(1, light_shots="#ff0000 solid", shot_lamp="switch_10 lamp_5 lamp_6\nswitch_11 lamp_9",
                        lamps="lamp_3 lamp_5", lamp_pattern="blink"))
    heck.t._ball(g)
    g.switch(20)
    seen = set()
    for _ in range(60):
        g.tick(10)
        seen.add((_lamp(g, 3), _lamp(g, 5), _lamp(g, 6), _lamp(g, 9)))
    assert {s[1:] for s in seen} == {(8, 8, 0)} and {s[0] for s in seen} == {0, 8}


@pytest.mark.parametrize("label", ["jetsons-V004", "dominos-V006", "rob_zombie-V026"])
def test_the_check_takes_the_keys_and_says_no_shot_has_a_known_lamp(heck, label, tmp_path):
    (tmp_path / "title.cfg").write_text("")
    text = ("name = A\ntitle = A\nstart = switch_20\nshots = switch_21\npoints = 1000\nseconds = 20\nstarts_on = select\n"
            "ends_on = clock\nlight_shots = #ff0000 pulse\n")
    (tmp_path / "a.mode").write_text(text)
    port = heck.mk.load_port(label)
    problems = str(heck.mk.check_modes(str(tmp_path), port)[1])
    assert "no insert is known" in problems and "starts_on" not in problems and "ends_on" not in problems
    (tmp_path / "title.cfg").write_text("shot_lamp = switch_21 lamp_4\n")
    modes, problems = heck.mk.check_modes(str(tmp_path), port)[:2]
    assert not problems, problems
    body = heck.ph.pack_mode(modes[0], port)[-32:]
    assert body[0] == 1 and body[3] == 3 and body[4:12] == b"\x10" + bytes(7) and body[12] == 1 and not body[16]
    for b, want in ((R, 3), (L, 4)):
        assert b == 1 << want                               # the bits every pinHeck board uses
    assert heck.ph.H.HOOKS[port["prg"]]["cabinet"]
