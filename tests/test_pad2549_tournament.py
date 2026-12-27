"""PAD-2549: League night as a knockout bracket or as pin-golf (core/league.py), from the machines' own posts."""

import json
import random

import pytest

from pinball_decryptor.core import league as L
from tests.test_pad2340_league import _night, _play_out, _report

GAMES = ["Godzilla", "Deadpool", "Rush"]


def _again(night):
    """The night as the app reads it back from its file; the games being played go on."""
    kept = json.loads(json.dumps(night.keep()))
    back = L.Night.load(kept, night._rng, night._clock)
    assert dict(back.keep(), next=0) == dict(night.keep(), next=0)
    back._live, back._over, back._alive = night._live, night._over, night._alive
    return back


def _address(m):
    return "10.0.0.%d" % m["id"]


def _by_name(night):
    return {p["name"]: p["id"] for p in night.players}


# ------------------------------------------------------------------------------------------------ the knockout
def test_eight_players_play_down_to_a_winner():
    n = _night(8, GAMES, "knockout")
    n.start()
    assert [len(r) for r in n.rounds] == [4] and n.view()["rounds"] == 3
    number = 0
    while n.state == "on":
        m = next(m for m in n.matches() if m["id"] in n.next_up())
        machine, number = n.machine(m["machine"]), number + 1
        better = max(m["players"], key=lambda p: -p)              # P1 beats everyone, then P2, P3 ...
        scores = [900 if p == better else 100 for p in m["players"]]
        assert n.take(_address(machine), _report(machine["name"], scores, number)) == ("filled", m)
        n = _again(n)
    assert number == 7 and n.winners() == ["P1"]
    rows = n.standings()
    assert [r["place"] for r in rows] == [1, 2, 3, 3, 5, 5, 5, 5]
    assert [r["wins"] for r in rows][:2] == [3, 2]
    v = n.view()
    assert [len(r) for r in v["bracket"]] == [4, 2, 1]
    assert [p["name"] for p in v["bracket"][2][0]["players"] if p["won"]] == ["P1"]
    assert [len(w) for w in v["won"]] == [4, 2, 0]                # the final's moment is the night's own


@pytest.mark.parametrize("players", [2, 3, 5, 6, 7, 8, 9, 16, 17, 31, 32])
def test_every_bracket_is_fair(players):
    for seed in range(12):
        n = _night(players, GAMES[:1 + seed % 3], "knockout", seed=seed)
        levels, promised = n.games_each()
        n.start()
        first = {p for m in n.rounds[0] for p in m["players"]}
        assert len(n.view()["sits"]) == players - len(first)
        while n.state == "on":
            for m in [m for m in n.matches() if m["id"] in n.next_up()]:
                machine = n.machine(m["machine"])
                playing = [x["id"] for x in n.matches() if not x["scores"]]
                n.take(_address(machine), _report(machine["name"], n._rng.sample(range(10 ** 6), 2), m["id"]))
                assert m["scores"] and m["id"] in playing
            if seed < 2:
                n = _again(n)
        assert (len(n.rounds), len(n.matches())) == (levels, promised) == (n._levels(), players - 1)
        lost = [m["players"][m["scores"].index(min(m["scores"]))] for m in n.matches()]
        assert len(set(lost)) == players - 1                      # out at once: nobody loses twice
        for i, m in enumerate(n.matches()):
            assert not set(m["players"]) & set(lost[:i])
        seen = set()
        for level, r in enumerate(n.rounds):                      # whoever has a bye plays in round 2
            new = {p for m in r for p in m["players"]} - seen
            assert level < 2 or not new
            seen |= new
        assert [len(n.winners()), len(seen)] == [1, players]


def test_the_next_match_does_not_wait_for_the_round():
    n = _night(8, ["Godzilla"], "knockout")
    n.start()
    for s in (0, 1):
        n.type_scores(n._slot(0, s)["id"], [2, 1])
    assert n._slot(1, 0) and not n._slot(1, 1) and n.view()["round"] == 1
    assert n._slot(1, 0)["id"] in {m["id"] for m in n.view()["matches"]}


def test_a_match_drawn_later_does_not_come_before_the_one_on_the_machine():
    """Round 3's first match can be on a machine when round 2's last one is drawn for it."""
    n = _night(16, ["Godzilla"], "knockout")
    n.start()
    for s in range(4):
        n.type_scores(n._slot(0, s)["id"], [2, 1])
    for s in (4, 5, 6):
        n.type_scores(n._slot(0, s)["id"], [2, 1])
    for s in (0, 1):
        n.type_scores(n._slot(1, s)["id"], [2, 1])
    n.type_scores(n._slot(1, 2)["id"], [2, 1])
    late, = [m for m in n.rounds[0] if not m["scores"]]
    n.move_match(late["id"], n.machines[0]["id"])                 # it is there already: nothing changes
    n.type_scores(late["id"], [2, 1])
    semi, last = n._slot(2, 0), n._slot(1, 3)
    assert n.current(n.machines[0]["id"]) is semi and last["id"] > semi["id"]
    assert n.view()["matches"][0]["round"] == 2 and semi["id"] in {m["id"] for m in n.view()["matches"]}


def test_a_moved_match_waits_behind_the_one_being_played():
    for fmt in ("knockout", "groups"):
        n = _night(8, GAMES[:2], fmt)
        n.start()
        a, b = (n.current(m["id"]) for m in n.machines)
        n.move_match(a["id"], n.machines[1]["id"])
        assert n.current(n.machines[1]["id"]) is b
        n.remove_machine(n.machines[0]["id"])
        assert n.current(n.machines[-1]["id"]) is b


def test_a_tie_is_played_again():
    n = _night(2, ["Godzilla"], "knockout")
    n.start()
    m = n.matches()[0]
    what, other = n.take("10.0.0.1", _report("Godzilla", [5, 5]))
    assert (what, other["why"]) == ("aside", L.TIE) and not m["scores"]
    with pytest.raises(L.LeagueError, match="tie"):
        n.type_scores(m["id"], [7, 7])
    with pytest.raises(L.LeagueError, match="tie"):
        n.use_other(other["id"], m["id"])
    assert len(n.others) == 1
    assert n.take("10.0.0.1", _report("Godzilla", [5, 6], 2)) == ("filled", m) and n.state == "done"


def test_a_score_put_right():
    n = _night(4, ["Godzilla", "Rush"], "knockout")
    n.start()
    one, two = n._slot(0, 0), n._slot(0, 1)
    n.type_scores(one["id"], [9, 1])
    n.type_scores(two["id"], [9, 1])
    final = n._slot(1, 0)
    assert set(final["players"]) == {one["players"][0], two["players"][0]}
    n.type_scores(one["id"], [1, 9])                              # the final is not played: it gets the other player
    again = n._slot(1, 0)
    assert set(again["players"]) == {one["players"][1], two["players"][0]} and again["machine"] == final["machine"]
    n.clear_scores(one["id"])
    assert not n._slot(1, 0) and len(n.rounds) == 1
    n.type_scores(one["id"], [9, 1])
    n.type_scores(n._slot(1, 0)["id"], [9, 1])
    assert n.state == "done"
    n.type_scores(one["id"], [8, 1])                              # the same one wins
    for change in (lambda: n.type_scores(one["id"], [1, 8]), lambda: n.clear_scores(one["id"])):
        with pytest.raises(L.LeagueError, match="next match is played already"):
            change()
    n.clear_scores(n._slot(1, 0)["id"])
    assert n.state == "on"
    n.type_scores(one["id"], [1, 8])
    assert one["players"][1] in n._slot(1, 0)["players"]


def test_a_knockout_ended_early():
    n = _night(8, GAMES, "knockout")
    n.start()
    for s in (0, 1, 2):
        n.type_scores(n._slot(0, s)["id"], [2, 1])
    n.type_scores(n._slot(1, 0)["id"], [2, 1])
    n.finish()
    assert n.state == "done" and len(n.matches()) == 4
    # the player of the match that was not played, the other two of it and those still in
    assert len(n.winners()) == 4 and n.view()["won"] == [[], []]
    m = n._slot(0, 2)
    n.type_scores(m["id"], [1, 2])                                # nothing is drawn again
    assert n.state == "done" and len(n.matches()) == 4 and _again(n).winners() == n.winners()
    n.new_night()
    assert not n.seats and n.state == "setup" and _again(n)


def test_who_is_in_the_bracket_stays_in_it():
    n = _night(3, ["Godzilla"], "knockout")
    n.start()
    bye = next(p for p in n.active() if p["name"] in n.view()["sits"])
    with pytest.raises(L.LeagueError, match="Type 0 for"):
        n.remove_player(bye["id"])
    with pytest.raises(L.LeagueError, match="nobody can join"):
        n.add_players(["Late"])
    m = n.add_machine("Rush")
    n.type_scores(n.matches()[0]["id"], [2, 1])
    assert n.matches()[1]["machine"] == m["id"]                   # the machine that joined, played least


# ------------------------------------------------------------------------------------------------ pin-golf
class Machine:
    """A machine that sends its live events and then its report, as the SDK's score feed says."""

    def __init__(self, night, machine, count, number=1, counted=True, **report):
        self.night, self.name, self.address = night, machine["name"], _address(machine)
        self.count, self.number, self.report, self.lost = count, number, report, False
        self.scores, self.player, self.ball = [0] * (count if counted else 1), 1, 1
        self.send("game_start")

    def send(self, event):
        if not self.lost:
            assert self.night.take(self.address, dict(_report(self.name, list(self.scores), self.number), event=event,
                                                      player=self.player, ball=self.ball)) == ("live", None)

    def balls(self, made, first=1):
        """*made*: for each ball, for each player ``(points while playing, bonus)``."""
        for ball, turns in enumerate(made, first):
            for player, (points, bonus) in enumerate(turns, 1):
                self.scores += [0] * (player - len(self.scores))
                if player != self.player:
                    self.player, self.ball = player, ball
                    self.send("player_change")
                self.player, self.ball = player, ball
                self.send("ball_start")
                self.scores[player - 1] += points
                self.send("score")
                self.send("ball_end")
                self.scores[player - 1] += bonus
        return self

    def over(self, end=True):
        if end:
            self.send("game_end")
        return self.night.take(self.address, _report(self.name, self.scores, self.number, **self.report))


def _golf(players=4, games=("Godzilla",), target=1000, **more):
    n = _night(players, games, "golf", **more)
    for m in n.machines:
        n.set_target(m["id"], target)
    return n


@pytest.mark.parametrize("players", [4, 6])
def test_three_machines_rank_the_players_by_balls(players):
    n = _golf(players, GAMES)
    n.start()
    assert n.games_each() == (3, 3 * (1 if players == 4 else 2))
    ids, number = _by_name(n), 0
    # which ball P1 .. P6 reach the target on, on each machine; 0: never
    plan = {"P1": (1, 1, 2), "P2": (1, 2, 2), "P3": (3, 1, 0), "P4": (0, 0, 0), "P5": (2, 2, 2), "P6": (3, 3, 0)}
    wanted = {ids[name]: dict(zip([m["id"] for m in n.machines], balls)) for name, balls in plan.items() if name in ids}
    while n.state == "on":
        m = next(m for m in n.matches() if m["id"] in n.next_up())
        want, number = [wanted[p][m["machine"]] for p in m["players"]], number + 1
        got = Machine(n, n.machine(m["machine"]), len(want), number).balls(
            [[(1000 if b == w else 10, 5) for w in want] for b in (1, 2, 3)]).over()
        assert got == ("filled", m) and m["balls"] == want
        n = _again(n)
    rows = {r["name"]: r for r in n.standings()}
    assert [r["name"] for r in n.standings()] == (["P1", "P2", "P3", "P4"] if players == 4
                                                  else ["P1", "P2", "P5", "P3", "P6", "P4"])
    assert (rows["P1"]["points"], rows["P3"]["points"], rows["P4"]["points"]) == (4, 8, 12)
    assert (rows["P1"]["wins"], rows["P3"]["wins"], rows["P4"]["wins"]) == (3, 2, 0) and n.winners() == ["P1"]


def test_equal_balls_go_by_the_targets_reached():
    n = _golf(3, GAMES[:2])
    n.start()
    ids = _by_name(n)
    want = {ids["P1"]: (1, 0), ids["P2"]: (2, 3), ids["P3"]: (3, 2)}
    for i, m in enumerate(n.matches()):
        n.type_scores(m["id"], [want[p][i] for p in m["players"]])
    assert [(r["name"], r["points"], r["place"]) for r in n.standings()] == [("P2", 5, 1), ("P3", 5, 1), ("P1", 5, 3)]


def test_nobody_reached_a_target_so_nobody_won():
    n = _golf(2)
    n.start()
    n.type_scores(n.matches()[0]["id"], [0, 0])
    assert n.state == "done" and n.winners() == [] and n.view()["won"] == [[]]


def test_a_target_reached_by_the_bonus():
    n = _golf(2)
    n.start()
    m = n.matches()[0]
    # the first on ball 2's bonus (seen as the other player comes up), the other on their last one (only in the report)
    low = (10, 0)
    game = Machine(n, n.machines[0], 2).balls([[low, low], [(10, 990), low], [low, (10, 990)]])
    assert game.over(end=False) == ("filled", m) and m["balls"] == [2, 3]


def test_a_target_reached_by_the_bonus_of_one_player_alone():
    """Seen as the next ball starts, which is not the one that did it."""
    n = _golf(2)
    n.start()
    game = Machine(n, n.machines[0], 2)
    game.scores, game.player, game.ball = [0, 990], 2, 1
    game.send("ball_start")
    game.scores[1] = 1000
    game.ball = 2
    game.send("ball_start")
    assert n._live[n.machines[0]["id"]]["aim"][1]["hit"] == 1


@pytest.mark.parametrize("started, ball", [(True, 1), (False, 0)])
def test_the_bonus_comes_with_the_next_balls_number(started, ball):
    """A Stern counts the ball up before the next one starts, and a score sent in between has the new number. It was the
    ball before, once the ball's start says so. Without that start it can't be told."""
    n = _golf(2)
    n.start()
    game = Machine(n, n.machines[0], 2)
    game.scores, game.player, game.ball = [0, 990], 2, 1
    game.send("ball_start")
    game.scores[1], game.ball = 1000, 2
    game.send("score")
    if started:
        game.send("ball_start")
    game.scores[1], game.ball = 1500, 2
    game.send("score")
    game.ball = 3
    game.send("ball_start")
    assert (n._live[n.machines[0]["id"]]["aim"][1]["hit"] or 0) == ball


#: a real two-player game on an emulated Godzilla LE 1.17, balls drained and bonuses counted: (event, player, ball, scores)
GODZILLA = [
    ("game_start", 1, 0, [0]), ("ball_start", 1, 1, [0]), ("ball_end", 1, 1, [8132960]), ("mode_end", 1, 1, [8882960, 0]),
    ("player_change", 2, 0, [8882960, 0]), ("ball_start", 2, 1, [8882960, 0]), ("ball_end", 2, 1, [8882960, 3461940]),
    ("mode_end", 2, 1, [8882960, 4211940]), ("player_change", 1, 1, [8882960, 4211940]),
    ("ball_start", 1, 2, [8882960, 4211940]), ("ball_end", 1, 2, [9286940, 4211940]),
    ("mode_end", 1, 2, [10036940, 4211940]), ("player_change", 2, 1, [10036940, 4211940]),
    ("ball_start", 2, 2, [10036940, 4211940]), ("ball_end", 2, 2, [10036940, 7119900]),
    ("mode_end", 2, 2, [10036940, 7869900]), ("player_change", 1, 2, [10036940, 7869900]),
    ("ball_start", 1, 3, [10036940, 7869900]), ("ball_end", 1, 3, [10998880, 7869900]),
    ("mode_end", 1, 3, [11748880, 7869900]), ("player_change", 2, 2, [11748880, 7869900]),
    ("ball_start", 2, 3, [11748880, 7869900]), ("ball_end", 2, 3, [11748880, 8313880]),
    ("mode_start", 2, 3, [11748880, 8313880])]


@pytest.mark.parametrize("target, balls", [
    (4000000, [1, 1]), (8132960, [1, 3]), (8500000, [1, 3]), (8882961, [2, 3]), (9063881, [2, 0]), (9500000, [2, 0]),
    (10036941, [3, 0]), (11748880, [3, 0]), (11748881, [0, 0])])
def test_a_real_game_of_godzilla(target, balls):
    """A player's bonus counts for the ball it was made on, and the report comes before the end of the game."""
    n = _golf(2, target=target)
    n.start()
    m, at = n.matches()[0], _address(n.machines[0])
    for event, player, ball, scores in GODZILLA:
        assert n.take(at, dict(_report("Godzilla", scores), event=event, player=player, ball=ball)) == ("live", None)
    assert n.take(at, _report("Godzilla", [11748880, 9063880])) == ("filled", m) and m["balls"] == balls


def test_a_last_bonus_the_game_says_itself():
    n = _golf(2)
    n.start()
    m = n.matches()[0]
    low = (10, 0)
    assert Machine(n, n.machines[0], 2).balls([[low, low], [low, low], [low, (10, 990)]]).over() == ("filled", m)
    assert m["balls"] == [0, 3]


@pytest.mark.parametrize("dead", [1, 2, 3])
def test_lost_events_are_never_guessed_over(dead):
    """Whatever is lost from a ball on, a match gets the right balls or none."""
    for hit in (1, 2, 3):
        for back in (dead + 1, 4):
            n = _golf(2)
            n.start()
            m, low = n.matches()[0], (10, 0)
            game = Machine(n, n.machines[0], 2)
            for ball in (1, 2, 3):
                game.lost = dead <= ball < back
                game.balls([[(1000 if ball == hit else 10, 0), low]], first=ball)
            what, got = game.over(end=back < 4)
            if what == "filled":
                assert m["balls"] == [hit, 0]
            else:
                assert got["why"] == L.UNSURE % n.player(m["players"][0])["name"] and got["balls"] is None
                assert dead <= hit                                # what was seen is known


def test_lost_events_at_random():
    rng = random.Random(4)
    filled = 0
    for _ in range(400):
        n = _golf(3)
        n.start()
        m, game = n.matches()[0], None
        want = [rng.randrange(4) for _ in range(3)]
        game = Machine(n, n.machines[0], 3)
        send, game.send = game.send, lambda event: rng.random() < 0.2 or send(event)
        game.balls([[(1000, 0) if b == w and rng.random() < 0.5 else (0, 1000) if b == w else (10, 5) for w in want]
                    for b in (1, 2, 3)])
        if game.over(end=rng.random() < 0.8)[0] == "filled":
            filled += 1
            assert m["balls"] == want
    assert filled > 100


def test_without_live_events_only_a_miss_is_known():
    n = _golf(2, ["Godzilla", "Rush"])
    n.start()
    a, b = n.matches()
    first, second = (n.machine(m["machine"]) for m in (a, b))
    what, other = n.take(_address(first), _report(first["name"], [5, 2000]))
    assert what == "aside" and n.player(a["players"][1])["name"] in other["why"] and "Type the balls" in other["why"]
    with pytest.raises(L.LeagueError, match="did not say on which ball"):
        n.use_other(other["id"], a["id"])
    n.type_scores(a["id"], [0, 2])
    assert a["balls"] == [0, 2] and n.view()["matches"][0]["players"][1]["score"] == ""
    assert n.take(_address(second), _report(second["name"], [5, 999])) == ("filled", b) and b["balls"] == [0, 0]


def test_the_app_opened_again_during_a_game():
    n = _golf(2)
    n.start()
    m, low = n.matches()[0], (10, 0)
    game = Machine(n, n.machines[0], 2).balls([[low, low]])
    n._live = {}
    game.balls([[low, (1000, 0)], [(1000, 0), low]], first=2)
    assert game.over() == ("filled", m) and m["balls"] == [3, 2]


def test_a_five_ball_game_and_a_ball_too_many():
    n = _golf(2)
    n.set_balls(5)
    n.start()
    m, low = n.matches()[0], (10, 0)
    Machine(n, n.machines[0], 2).balls([[low, low]] * 3 + [[(1000, 0), low], [low, low]]).over()
    assert m["balls"] == [4, 0] and n.match_points(m) == [4, 6]
    n = _golf(2)                                                  # an extra ball that counts on
    n.start()
    m = n.matches()[0]
    Machine(n, n.machines[0], 2).balls([[low, low]] * 3 + [[(1000, 0), low]]).over()
    assert m["balls"] == [3, 0]


def test_an_extra_ball_of_the_same_number():
    n = _golf(2)
    n.start()
    game = Machine(n, n.machines[0], 2)
    for score in (0, 10, 1000):                                   # ball 1, ball 1 again, then its bonus as ball 2 starts
        game.scores[0] = score
        game.ball = 2 if score == 1000 else 1
        game.send("ball_start")
    assert n._live[n.machines[0]["id"]]["aim"][0]["hit"] == 1


def test_scores_that_come_one_player_at_a_time_and_names_in_another_order():
    n = _golf(2)
    n.start()
    m = n.matches()[0]
    ours = [n.player(p)["name"] for p in m["players"]]
    low = (10, 0)
    game = Machine(n, n.machines[0], 2, counted=False, names=ours[::-1]).balls([[(1000, 0), low], [low, low], [low, (1000, 0)]])
    assert game.over() == ("filled", m) and m["balls"] == [3, 1]


def test_the_last_games_scores_are_not_this_games():
    n = _golf(2)
    n.start()
    m, low = n.matches()[0], (10, 0)
    game = Machine(n, n.machines[0], 2)
    game.scores = [5000, 6000]
    game.send("game_start")
    game.send("ball_start")                                       # not cleared yet
    game.scores = [0, 0]
    assert game.balls([[low, low], [(1000, 0), low], [low, low]]).over() == ("filled", m) and m["balls"] == [2, 0]


def test_a_late_report_leaves_the_next_game_alone():
    n = _golf(2, target=1000)
    n.start()
    m, low = n.matches()[0], (10, 0)
    game = Machine(n, n.machines[0], 2, number=7).balls([[(1000, 0), low]])
    assert n.take(game.address, _report("Godzilla", [1, 2, 3], 6))[0] == "aside"
    assert game.balls([[low, low], [low, low]], first=2).over() == ("filled", m) and m["balls"] == [1, 0]


def test_a_set_aside_game_of_golf_can_be_used():
    n = _golf(2, GAMES[:2])
    n.start()
    a, b = n.matches()
    low = (10, 0)
    n.type_scores(a["id"], [0, 1])
    Machine(n, n.machine(a["machine"]), 2).balls([[low, low], [(1000, 0), low], [low, low]]).over()
    other, = n.others
    assert (other["why"], other["balls"]) == (L.ALL_PLAYED, [2, 0])
    with pytest.raises(L.LeagueError, match="another target"):
        n.use_other(other["id"], b["id"])
    n = _again(n)
    n.use_other(other["id"], a["id"])
    assert n.match(a["id"])["balls"] == [2, 0]
    n.type_scores(a["id"], [1, 0])                                # put right: the machine's scores stay
    assert n.match(a["id"])["scores"] == other["scores"] and n.match(a["id"])["balls"] == [1, 0]
    n.clear_scores(a["id"])
    assert n.match(a["id"])["balls"] is None and _again(n)


def test_targets_and_balls():
    n = _night(2, GAMES[:2], "golf")
    a, b = n.machines
    n.set_target(a["id"], "18446744073709551616")
    n.set_target(a["id"], "500")
    with pytest.raises(L.LeagueError, match="target score first"):
        n.start()
    for bad in (-1, "1e5", "x", None, 1.5, True, 2 ** 64 + 1):
        with pytest.raises(L.LeagueError):
            n.set_target(b["id"], bad)
    n.set_target(b["id"], 900)
    for bad in (0, 11, "3", None):
        with pytest.raises(L.LeagueError):
            n.set_balls(bad)
    n.start()
    with pytest.raises(L.LeagueError, match="before the night starts"):
        n.set_balls(5)
    with pytest.raises(L.LeagueError, match="every machine a target"):
        n.set_target(a["id"], 0)
    n.set_target(a["id"], 600)
    n.type_scores(n.current(a["id"])["id"], [1, 2])
    with pytest.raises(L.LeagueError, match="played with this target"):
        n.set_target(a["id"], 700)
    n.set_target(b["id"], 700)
    for what in (lambda: n.remove_machine(b["id"]), lambda: n.move_match(n.current(b["id"])["id"], a["id"]),
                 lambda: n.add_machine("Rush"), lambda: n.remove_player(n.players[0]["id"]),
                 lambda: n.type_scores(n.current(b["id"])["id"], [4, 1])):
        with pytest.raises(L.LeagueError):
            what()


def test_what_the_page_gets_during_a_game():
    n = _golf(2)
    n.start()
    low = (10, 0)
    Machine(n, n.machines[0], 2).balls([[(1000, 0), low]])
    m, = n.view()["matches"]
    assert (m["state"], m["target"], [p["balls"] for p in m["players"]]) == ("playing", "1000", [1, 0])
    assert not any(p["missed"] or p["won"] or p["points"] for p in m["players"])


# ------------------------------------------------------------------------------------------------ the file
def test_a_file_from_before_and_junk():
    n = _night(4, fmt="groups")
    n.start()
    n.type_scores(n.matches()[0]["id"], list(range(1, 1 + len(n.matches()[0]["players"]))))
    doc = json.loads(json.dumps(n.keep()))
    for row in doc["machines"]:
        del row["target"]
    for m in (m for r in doc["rounds"] for m in r):
        del m["slot"], m["balls"]
    del doc["seats"], doc["golf_balls"]
    assert L.Night.load(doc).keep() == n.keep()

    n = _night(5, fmt="knockout")
    n.start()
    _play_out(n)
    good = json.dumps(n.keep())

    def spoil(change, text=good):
        doc = json.loads(text)
        change(doc)
        with pytest.raises(ValueError):
            L.Night.load(doc)
    spoil(lambda d: d.update(seats=[]))
    spoil(lambda d: d.update(seats=d["seats"][:-1]))
    spoil(lambda d: d.update(seats=d["seats"][::-1][:4] + d["seats"][:4][::-1]))
    spoil(lambda d: d.update(seats=[d["seats"][0]] * 8))
    spoil(lambda d: d.update(seats=7))
    spoil(lambda d: d["rounds"][2][0].update(slot=1))
    spoil(lambda d: d["rounds"][2][0].update(slot="0"))
    spoil(lambda d: d["rounds"][2][0].update(scores=[4, 4]))
    spoil(lambda d: d["rounds"][1][0].update(scores=d["rounds"][1][0]["scores"][::-1]))
    spoil(lambda d: d["rounds"][1][0].update(scores=None))

    n = _golf(2)
    n.start()
    n.type_scores(n.matches()[0]["id"], [1, 0])
    good = json.dumps(n.keep())
    spoil(lambda d: d.update(golf_balls=0), good)
    spoil(lambda d: d["machines"][0].update(target=0), good)
    spoil(lambda d: d["machines"][0].update(target="9"), good)
    spoil(lambda d: d["rounds"][0][0].update(balls=None), good)
    spoil(lambda d: d["rounds"][0][0].update(balls=[1]), good)
    spoil(lambda d: d["rounds"][0][0].update(balls=[1, 4]), good)
