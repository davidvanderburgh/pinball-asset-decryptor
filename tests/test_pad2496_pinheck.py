"""PAD-2496 on the pinHeck games (Jetsons, Domino's, Rob Zombie): co-op's awards, the characters and the game's own ball
save, played in the prebuilt runtime (padcards.c) on test_pad2367_runtimes.py's Jetsons."""
import importlib.util
import os

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
R, PICK = 1 << 3, 1 << 2
TITLE = {"coop": "on", "awards": "points, mode_points: rush points, modes_won, modes_started, longest_ball",
         "characters": "on"}
RUSH = dict(file="1_rush.mode", name="Rush", title="ASTRO RUSH", start="switch_20", start_count="1", shots="switch_10",
            points="1000", seconds="20", complete="4", complete_points="5000")


def _load(name, *p):
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, *p))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


@pytest.fixture(scope="module")
def heck():
    return _load("pad2496_t2367", "tests", "test_pad2367_runtimes.py").Heck()


def _game(heck, title, *modes):
    """heck.game with title.cfg's sections in the data, where build_prg puts them."""
    ph, was = heck.ph, heck.ph.pack_data
    ph.pack_data = lambda m, port, off=False: ph.with_coop(
        was(m, port, off) + ph.pack_levels(m, title) + ph.pack_cards(m, title), title)
    try:
        g = heck.game(*modes)
    finally:
        ph.pack_data = was
    g.set8(g.t["players"], 2)
    g.set8(g.t["ball_limit"], 4)
    return g


def _serve(g, p, ball):
    """Player p's ball waits to be launched."""
    g.set8(g.t["ball_active"], 0)
    g.tick(5)
    g.set8(g.t["player"], p)
    g.set8(g.t["ball"], ball)
    g.set8(g.t["phase"], 2)
    g.set8(g.t["ball_active"], 1)
    g.tick(5)


def _launch(g):
    g.set8(g.t["phase"], 3)
    g.tick(5)


def _press(g, bit):
    a = g.t["cabinet"]
    g.set8(a, bit)
    g.tick(30)
    g.set8(a, 0)
    g.tick(30)


def _game_over(g):
    g.set8(g.t["ball_active"], 0)
    g.tick(5)
    g.set8(g.t["ball"], 0)
    for p in range(1, 5):
        g.set32(g.t["score_array"] + 4 * p, 0)              # as the game does
    g.tick(5)


def test_a_whole_game_picks_plays_and_ends_with_the_awards(heck):
    g = _game(heck, TITLE, RUSH)
    _serve(g, 1, 1)
    assert "characters: the list is up for player 1" in g.log
    g.tick(120)
    texts = [s for _l, _x, s in g.texts]
    assert "PLAYER 1: CHOOSE" in texts and any(s.startswith("< THE CLOCK >  ") for s in texts)
    g.tick(2100)
    texts = [s for _l, _x, s in g.texts]
    assert "MODES LAST LONGER" in texts and "FLIPPERS MOVE  LAUNCH PICKS" in texts
    _press(g, R)
    _press(g, R)                                            # THE STAR
    _press(g, PICK)
    assert "characters: player 1 is THE STAR (the launch button)" in g.log
    _launch(g)
    g.switch(20)
    g.switch(10)
    assert g.get32(g.t["score_array"] + 4) == 2000          # 1000, doubled
    g.tick(3000)
    _serve(g, 2, 1)
    g.tick(150)
    assert "characters: the list is up for player 2" in g.log
    _press(g, R)                                            # THE ACE; THE STAR is taken
    _launch(g)
    assert "characters: player 2 is THE ACE (the ball is in play)" in g.log
    g.switch(20)
    g.set8(g.t["player"], 2)
    for _ in range(3):                                      # 4 x 75% = 3 shots (the stand-in game pays player 1)
        g.switch(10)
    assert "1_rush: COMPLETED" in g.log
    g.set32(g.t["score_array"] + 8, 1234567)
    g.tick(5)
    _game_over(g)
    log = g.log
    assert "co-op: game over - 2 players" in log and "co-op: award" not in log
    g.texts.clear()
    g.tick(10_100)
    assert "co-op: award MOST POINTS: PLAYER 2 with 1234567 as THE ACE" in g.log
    texts = [s for _l, _x, s in g.texts]
    assert "MOST POINTS" in texts and "PLAYER 2" in texts and "1,234,567  THE ACE" in texts
    g.tick(5 * 3600)
    for line in ("RUSH POINTS: PLAYER 1 with 2000", "MOST MODES WON: PLAYER 2 with 1", "MOST MODES STARTED: ALL PLAYERS with 1",
                 "LONGEST BALL (SEC): PLAYER 1 with 3"):
        assert "co-op: award " + line in g.log, g.log[-900:]
    assert "co-op: awards off the display" in g.log and g.get32(g.LOG + 16) == 0
    _serve(g, 1, 1)                                         # a new game: nobody has a character
    assert g.log.count("characters: the list is up for player 1") == 2


def test_the_clock_and_no_answer(heck):
    g = _game(heck, TITLE, RUSH, dict(RUSH, file="2_plain.mode", start="switch_21", use_handicap="no"))
    _serve(g, 1, 1)
    g.tick(20_100)
    assert "characters: player 1 is THE CLOCK (the time ran out)" in g.log
    _launch(g)
    g.switch(20)
    assert "1_rush: STARTED, seconds 25" in g.log           # 20 x 125%
    g.switch(21)
    assert "2_plain: STARTED, seconds 20" in g.log


@pytest.mark.parametrize("own, title, player, want", [
    (15000, dict(handicap="2 -2", handicap_ball_save="-12 -8 -4 4 10 15"), 1, "25 s, the game's own 15 s and +10"),
    (15000, dict(handicap="2 -2", handicap_ball_save="-12 -8 -4 4 10 15"), 2, "7 s, the game's own 15 s and -8"),
    (5000, dict(handicap="2 -2", handicap_ball_save="-12 -8 -4 4 10 15"), 2, "0 s, the game's own 5 s and -8"),
    (0, dict(handicap="2 -2", handicap_ball_save="-12 -8 -4 4 10 15"), 1, "10 s, the game's own 0 s and +10"),
])
def test_the_games_own_ball_save(heck, own, title, player, want):
    g = _game(heck, title, RUSH)
    _serve(g, player, 1)
    g.set32(g.t["save_timer"], own)
    _launch(g)
    if not own:
        assert "ball save:" not in g.log
        g.tick(2000)
    assert "ball save: player %d's is %s" % (player, want) in g.log
    left = g.get32(g.t["save_timer"])
    assert left == max(1, int(want.split()[0]) * 1000), left    # 1 ms: the game's own countdown ends it
    g.set32(g.t["save_timer"], 3000)                        # once a ball: another save is left alone
    g.tick(50)
    assert g.get32(g.t["save_timer"]) == 3000 and g.log.count("ball save:") == 1


def test_a_game_without_them_carries_nothing(heck):
    ph = heck.ph
    for t in ({}, {"coop": "on"}, {"awards": "on", "characters": "on"}, {"handicap_ball_save": "1 1 1 1 1 1"}):
        assert ph.pack_cards([RUSH], t) == b""
    assert len(ph.pack_cards([RUSH], TITLE)) == ph.CARDS_SIZE
