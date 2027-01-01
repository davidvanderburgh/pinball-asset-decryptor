"""PAD-2340: League night. The draws, points and standings (core/league.py), which match a machine's report fills, the
standings page (core/phone_page.py) and the Network tab's page (webui/league_host.py)."""

import collections
import importlib
import json
import os
import random
import re
import shutil
import subprocess
import sys
from types import SimpleNamespace

import pytest

from pinball_decryptor.core import league as L, machine_scan, phone_firewall as FW, phone_page as PP
from pinball_decryptor.webui import league_host as LH, phone_host as PH
from tests.test_pad2292_phone_page import LOCAL, Hub, _ask, _wait
from tests.webui_harness import web_app

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATIC = os.path.join(ROOT, "pinball_decryptor", "webui", "static")
A, B = "192.168.1.31", "192.168.1.32"


def _night(players=4, machines=("Godzilla", "Deadpool"), fmt="groups", rounds=2, seed=1):
    n = L.Night(random.Random(seed), clock=lambda: 0.0)
    n.set_format(fmt)
    n.set_rounds(rounds)
    n.add_players(["P%d" % (i + 1) for i in range(players)])
    for m in machines:
        n.add_machine(m)
    return n


def _report(game, scores, number=1, **more):
    return dict({"source": "PAD score feed", "game": game, "game_number": number, "players": len(scores), "scores": scores},
                **more)


def _names(night, match):
    return [night.player(p)["name"] for p in match["players"]]


def _on(night, name):
    return night.current(next(m["id"] for m in night.machines if m["name"] == name))


def _play_out(night):
    """Every match through :meth:`take`, as machines send them, until the night is over."""
    number = 0
    while night.state == "on":
        for m in [m for m in night.matches() if m["id"] in night.next_up()]:
            number += 1
            name = night.machine(m["machine"])["name"]
            what, got = night.take("10.0.0.%d" % m["machine"], _report(
                name + " 1.10", [night._rng.randrange(10 ** 9) for _ in m["players"]], number))
            assert (what, got) == ("filled", m)
        assert number < 2000


# ------------------------------------------------------------------------------------------------ the draws
@pytest.mark.parametrize("machines", [1, 2, 3, 6])
@pytest.mark.parametrize("fmt", ("groups", "pairs", "best"))        # the others: test_pad2549_tournament.py
def test_every_draw_is_fair(fmt, machines):
    for players in (2, 3, 4, 5, 6, 7, 9, 13, 16, 32):
        n = _night(players, ["Game%s" % c for c in "ABCDEF"[:machines]], fmt, rounds=3)
        n_rounds, promised = n.games_each()
        n.start()
        _play_out(n)
        assert (len(n.rounds), len(n.matches())) == (n_rounds, promised)
        everyone = {p["id"] for p in n.players}
        for r in n.rounds:
            who = [p for m in r for p in m["players"]]
            assert len(who) == len(set(who)) and all(2 <= len(m["players"]) <= 4 for m in r)
            assert set(who) == everyone or (fmt == "pairs" and players % 2 and len(who) == players - 1)
        if fmt == "pairs":
            met = collections.Counter(frozenset(m["players"]) for m in n.matches())
            assert len(met) == players * (players - 1) // 2 and set(met.values()) == {1}
        if fmt == "best":
            seen = collections.Counter((p, m["machine"]) for m in n.matches() for p in m["players"])
            assert len(seen) == players * machines and set(seen.values()) == {1}
        else:
            used = collections.Counter(m["machine"] for m in n.matches())
            assert max(used.values()) - min(used.values()) <= (len(n.rounds) if fmt == "pairs" else 1)
        assert all(r["played"] for r in n.standings())


def test_going_first_goes_round():
    n = _night(4, ["Godzilla"], "groups", rounds=8)
    n.start()
    _play_out(n)
    assert set(collections.Counter(m["players"][0] for m in n.matches()).values()) == {2}


def test_what_a_night_needs():
    n = _night(1, ["Godzilla"])
    with pytest.raises(L.LeagueError, match="2 players"):
        n.start()
    n = _night(4, [])
    with pytest.raises(L.LeagueError, match="1 machine"):
        n.start()
    n.add_machine("Godzilla")
    n.start()
    with pytest.raises(L.LeagueError):
        n.set_format("pairs")


# ------------------------------------------------------------------------------------------------ points, by hand
def test_match_play_points_and_a_tie():
    n = _night(4, ["Godzilla"], "groups", rounds=2)
    n.start()
    m = n.matches()[0]
    n.type_scores(m["id"], [100, 400, 400, 50])
    assert n.match_points(m) == [3, 6, 6, 1]                    # the tie shares 7 and 5
    names = _names(n, m)
    table = {r["name"]: (r["place"], r["points"], r["wins"], r["played"]) for r in n.standings()}
    assert table == {names[1]: (1, 6, 0, 1), names[2]: (1, 6, 0, 1), names[0]: (3, 3, 0, 1), names[3]: (4, 1, 0, 1)}
    assert len(n.rounds) == 2                                   # the next round drew itself
    m = n.matches()[1]
    n.type_scores(m["id"], [4, 3, 2, 1])
    assert n.state == "done"
    want = collections.Counter({names[0]: 3, names[1]: 6, names[2]: 6, names[3]: 1})
    for who, points in zip(_names(n, m), (7, 5, 3, 1)):
        want[who] += points
    assert {r["name"]: r["points"] for r in n.standings()} == want
    top = max(want.values())
    assert set(n.winners()) <= {w for w in want if want[w] == top} and n.winners()


def test_groups_of_three_and_two():
    n = _night(5, ["Godzilla", "Deadpool"], "groups", rounds=1)
    n.start()
    for m in list(n.matches()):
        n.type_scores(m["id"], list(range(len(m["players"]), 0, -1)))
    assert sorted(n.match_points(m) for m in n.matches()) == [[7, 1], [7, 4, 1]]


def test_everyone_plays_everyone_points():
    n = _night(3, ["Godzilla"], "pairs")
    n.start()
    for m in n.matches():                                       # P1 beats all, P2 beats P3
        n.type_scores(m["id"], [{"P1": 30, "P2": 20, "P3": 10}[w] for w in _names(n, m)])
    assert [(r["name"], r["points"], r["place"]) for r in n.standings()] == [("P1", 2, 1), ("P2", 1, 2), ("P3", 0, 3)]
    assert n.winners() == ["P1"]


def test_best_score_points_count_over_all_groups():
    n = _night(5, ["Godzilla"], "best")
    n.start()
    scores = {"P1": 500, "P2": 400, "P3": 300, "P4": 200, "P5": 100}
    for m in n.matches():
        n.type_scores(m["id"], [scores[w] for w in _names(n, m)])
    assert [(r["name"], r["points"]) for r in n.standings()] == [("P1", 100), ("P2", 90), ("P3", 85), ("P4", 84), ("P5", 83)]


# ------------------------------------------------------------------------------------------------ whose report it is
@pytest.fixture
def two():
    n = _night()
    n.start()
    return n


def test_a_report_fills_the_match_of_its_machine(two):
    m = _on(two, "Godzilla")
    what, got = two.take(A, _report("Godzilla LE 1.17", [5, 9]))
    assert what == "filled" and got is m and m["scores"] == [5, 9] and m["by"] == "feed"
    assert two.machines[0]["address"] == A and not two.machines[1]["address"]
    two.take(B, _report("Deadpool LE 1.16", [7, 3]))
    assert len(two.rounds) == 2 and two.round_now() == 2


def test_the_same_report_again_is_one_game(two):
    doc = _report("Godzilla LE 1.17", [5, 9], time=1000)
    assert two.take(A, doc)[0] == "filled"
    two.take(B, _report("Deadpool LE 1.16", [7, 3]))
    assert two.take(A, dict(doc)) == ("", None) and not two.others
    kept = L.Night.load(json.loads(json.dumps(two.keep())))     # also after the app was closed
    assert kept.take(A, dict(doc)) == ("", None)


def test_a_machine_restarted_counts_from_one_again(two):
    two.take(A, _report("Godzilla LE 1.17", [5, 9], number=1))
    two.take(B, _report("Deadpool LE 1.16", [7, 3], number=1))
    assert two.take(A, _report("Godzilla LE 1.17", [6, 2], number=1))[0] == "filled"


@pytest.mark.parametrize("doc,why", [
    (_report("Godzilla LE 1.17", [5]), "It had 1 player, and the match has 2."),
    (_report("Godzilla LE 1.17", [5, 6, 7]), "It had 3 players, and the match has 2."),
    (_report("Iron Maiden LE 1.18", [5, 6]), L.NOT_IN_NIGHT),
    (_report("Godzilla LE 1.17", [5, 6], game_type="cooperation"), L.NOT_STANDARD),
    (_report("Godzilla LE 1.17", [5, 6], game_type="timed"), L.NOT_STANDARD),            # PAD-2778
    (_report("Godzilla LE 1.17", [5, 6], challenge="Kaiju"), L.NOT_STANDARD)])
def test_a_game_that_does_not_fit_is_set_aside(two, doc, why):
    what, row = two.take(A, doc)
    assert what == "aside" and row["why"] == why and row["scores"] == doc["scores"]
    assert not two.has_scores() and "1.1" not in row["machine"]


def test_games_past_the_round_and_players_still_busy(two):
    two.take(A, _report("Godzilla LE 1.17", [5, 9], number=1))
    assert two.take(A, _report("Godzilla LE 1.17", [1, 2], number=2))[1]["why"] == L.ALL_PLAYED
    n = _night(3, ["Godzilla", "Deadpool"], "pairs")
    n.start()
    later = next(m for m in n.matches() if m["id"] not in n.next_up() and n.current(m["machine"]) is m)
    name = n.machine(later["machine"])["name"]
    assert n.take(A, _report(name, [5, 9]))[1]["why"] == L.STILL_PLAYING


def test_a_set_aside_game_can_be_used(two):
    row = two.take(A, _report("Iron Maiden LE 1.18", [5, 6]))[1]
    m = _on(two, "Godzilla")
    two.use_other(row["id"], m["id"])
    assert m["scores"] == [5, 6] and not two.others
    row = two.take(A, _report("Iron Maiden LE 1.18", [1, 2, 3], number=2))[1]
    with pytest.raises(L.LeagueError):
        two.use_other(row["id"], _on(two, "Deadpool")["id"])


def test_two_games_at_one_address(two):
    assert two.take(A, _report("Godzilla LE 1.17", [5, 9]))[0] == "filled"
    assert two.take(A, _report("Deadpool LE 1.16", [7, 3]))[0] == "filled"
    assert [m["address"] for m in two.machines] == [A, A]


def test_a_new_address_after_a_restart_of_the_app(two):
    two.take(A, _report("Godzilla LE 1.17", [5, 9]))
    two.take(B, _report("Deadpool LE 1.16", [7, 3]))
    n = L.Night.load(json.loads(json.dumps(two.keep())))
    assert n.take("192.168.1.77", _report("Godzilla LE 1.18", [1, 2]))[0] == "filled"
    assert n.machines[0]["address"] == "192.168.1.77"


def test_two_of_the_same_game_are_told_apart_by_address():
    n = _night(4, [])
    for address in (A, B):
        n.take(address, _report("Godzilla LE 1.17", [1]))
        n.add_heard(next(iter(n.heard)))
    assert [m["name"] for m in n.machines] == ["Godzilla LE", "Godzilla LE (2)"]
    n.start()
    assert n.take(B, _report("Godzilla LE 1.17", [1, 2], number=2))[0] == "filled"
    assert n.matches()[[m["machine"] for m in n.matches()].index(n.machines[1]["id"])]["scores"] == [1, 2]


@pytest.mark.parametrize("doc", [None, [], {}, {"source": "PAD score feed"}, _report("G", ["x"]), _report("G", []),
                                 _report("G", [-1, 2]), {"source": "other", "scores": [1, 2]}])
def test_junk_changes_nothing(two, doc):
    was = json.dumps(two.keep())
    assert two.take(A, doc) == ("", None) and json.dumps(two.keep()) == was


def test_the_game_being_played(two):
    m = _on(two, "Godzilla")
    two.take(A, _report("Godzilla LE 1.17", [100, 50], event="ball_start", player=2, ball=1))
    view = next(x for x in two.view()["matches"] if x["id"] == m["id"])
    assert view["state"] == "playing" and view["ball"] == 1 and [p["score"] for p in view["players"]] == ["100", "50"]
    assert [p["up"] for p in view["players"]] == [False, True] and not two.has_scores()


def _live_state(night, match, players, player, ball, event="ball_start"):
    night.take(A, _report("Godzilla LE 1.17", [0] * players, event=event, player=player, ball=ball))
    view = next(x for x in night.view()["matches"] if x["id"] == match["id"])
    return view["state"], [p["up"] for p in view["players"]]


def test_players_still_being_counted_in_ball_1(two):
    """PAD-2412: Pinball Brothers and Spooky's Unity games know of a player when that player's first ball starts, and
    anywhere players press Start one after the other."""
    m = two.current(two.machines[0]["id"])
    size = len(m["players"])
    assert size == 2
    assert _live_state(two, m, 1, 1, 0, "game_start") == ("playing", [True, False])
    assert _live_state(two, m, 1, 1, 1) == ("playing", [True, False])
    assert _live_state(two, m, 2, 2, 1) == ("playing", [False, True])
    assert _live_state(two, m, 2, 1, 2) == ("playing", [True, False])
    assert _live_state(two, m, 3, 3, 1)[0] == "up"              # more players than the match: another game
    assert _live_state(two, m, 1, 1, 1, "game_start")[0] == "playing"
    assert _live_state(two, m, 1, 1, 2)[0] == "up"              # ball 2 and still one player: another game


def test_a_live_report_that_comes_after_the_final_scores(two):
    """Seen on two emulated machines: the last ball's tilt is sent after the result, under the next game's number, and
    the next match showed the old game's scores."""
    two.take(A, _report("Godzilla LE 1.17", [100, 50], event="ball_end", player=2, ball=3))
    two.take(A, _report("Godzilla LE 1.17", [100, 50]))
    two.take(B, _report("Deadpool LE 1.16", [7, 3]))
    two.take(A, _report("Godzilla LE 1.17", [100, 50], event="ball_end", player=2, ball=3))
    two.take(A, _report("Godzilla LE 1.17", [100, 50], number=2, event="tilt", player=2, ball=3))
    assert {m["state"] for m in two.view()["matches"] if m["round"] == 2} == {"up"}
    two.take(A, _report("Godzilla LE 1.17", [0, 0], event="game_start"))       # restarted: it counts from 1 again
    two.take(A, _report("Godzilla LE 1.17", [10, 0], event="ball_end", player=1, ball=1))
    assert [m["state"] for m in two.view()["matches"] if m["round"] == 2].count("playing") == 1
    two.take(B, _report("Deadpool LE 1.16", [0, 0], number=2, event="ball_start", player=1, ball=1))
    assert [m["state"] for m in two.view()["matches"] if m["round"] == 2] == ["playing"] * 2


# ------------------------------------------------------------------------------------------------ putting things right
def test_a_correction_and_taking_scores_out(two):
    two.take(A, _report("Godzilla LE 1.17", [5, 9]))
    m = two.matches()[[x["by"] for x in two.matches()].index("feed")]
    two.type_scores(m["id"], [50, 9])
    assert m["by"] == "hand" and two._wins(m) == [m["players"][0]]
    two.use_other(two.take(A, _report("Iron Maiden 1.0", [3, 4]))[1]["id"], m["id"])
    two.clear_scores(m["id"])
    assert m["scores"] is None and two.others[0]["scores"] == [3, 4]
    for bad in ([1], [1, "2"], [1, -2], [1, None], "12"):
        with pytest.raises(L.LeagueError):
            two.type_scores(m["id"], bad)


def test_someone_leaves_and_someone_joins(two):
    gone = two.players[0]
    two.remove_player(gone["id"])
    two.add_players(["Late", "Later"])
    for m in list(two.matches()):
        two.type_scores(m["id"], [2, 1])
    drawn = [p for m in two.rounds[1] for p in m["players"]]
    assert gone["id"] not in drawn and len(drawn) == 5
    assert next(r for r in two.standings() if r["id"] == gone["id"])["out"]


def test_a_machine_breaks_down(two):
    m = _on(two, "Godzilla")
    two.remove_machine(two.machines[0]["id"])
    assert two.machine(m["machine"])["name"] == "Deadpool" and len(two.machines) == 1
    with pytest.raises(L.LeagueError):
        two.remove_machine(two.machines[0]["id"])


def test_ending_early_and_a_new_night(two):
    with pytest.raises(L.LeagueError):
        two.finish()
    two.take(A, _report("Godzilla LE 1.17", [5, 9]))
    two.finish()
    assert two.state == "done" and len(two.matches()) == 1 and len(two.winners()) == 1
    two.new_night()
    assert two.state == "setup" and len(two.players) == 4 and not two.matches()


def test_a_night_is_kept_and_junk_is_refused(two):
    two.take(A, _report("Godzilla LE 1.17", [5, 2 ** 60 + 1]))
    kept = json.loads(json.dumps(two.keep()))
    assert L.Night.load(kept).keep() == two.keep()
    for key, value in (("version", 2), ("format", "x"), ("state", "setup"), ("players", 3), ("rounds", []),
                       ("machines", []), ("seen", None), ("rounds_wanted", 0)):
        with pytest.raises(ValueError):
            L.Night.load(dict(kept, **{key: value}))
    assert str(2 ** 60 + 1) in json.dumps(two.view())           # as text, so a page keeps every digit


# ------------------------------------------------------------------------------------------------ the standings page
class LeagueHub(Hub):
    def __init__(self, night):
        super().__init__()
        self.night, self.filled, self.phone, self.league = night, [], False, True

    def phone_on(self):
        return self.phone

    def alerts_on(self):
        return False

    def league_on(self):
        return self.league

    def league_state(self):
        return self.night.view()

    def league_text(self):
        return {"lang": "de", "words": {"Standings": "</script><b>"}}

    def score_posted(self, address, doc):
        self.filled.append(self.night.take(address, doc)[0])


@pytest.fixture
def served(two):
    hub = LeagueHub(two)
    server = PP.PhoneServer(hub, port=0, bind="127.0.0.1", home=PP._Home(read=lambda: dict(LOCAL))).start()
    yield hub, server
    server.close()


def _get(server, path, **kw):
    return _ask(server, "GET", path, key=kw.pop("key", None), **kw)


def test_no_key_opens_the_standings_and_nothing_else(served):
    hub, server = served
    code, body, head = _get(server, "/night")
    assert code == 200 and b"</script><b>" not in body and "default-src" in head["Content-Security-Policy"]
    code, body, _h = _get(server, "/night/state")
    assert code == 200 and json.loads(body)["name"] == "League night" and b"address" not in body
    code, _b, head = _get(server, "/")                          # the bare address leads to the standings
    assert (code, head["Location"]) == (302, "/night")
    for path in ("/p", "/p/state", "/p/screen/frame?after=0"):   # the phone page is off
        assert _get(server, path, key=Hub.KEY)[0] == 404
    assert _ask(server, "POST", "/night/state", {})[0] in (404, 405)
    assert _ask(server, "POST", "/p/press", {"name": "back"})[0] in (403, 404) and not hub.pressed
    hub.phone = True
    assert _get(server, "/p/state")[0] == 403
    hub.league = False
    assert _get(server, "/night")[0] == _get(server, "/night/state")[0] == 404


def test_the_page_is_for_the_home_network_only(served):
    _hub, server = served
    assert _get(server, "/night/state", Host="evil.example")[0] == 403


def test_a_posted_game_shows_on_the_page(served):
    hub, server = served
    assert _ask(server, "POST", "/scores", _report("Godzilla LE 1.17", [5, 9]), key=None)[0] == 204
    assert _wait(lambda: hub.filled) == ["filled"]
    night = json.loads(_get(server, "/night/state")[1])
    assert sorted(r["points"] for r in night["standings"]) == ["0", "0", "1", "7"]


def test_jjps_own_sender_fills_a_match(served, tmp_path):
    """The real mode runtime of a Jersey Jack game (tools/jjp_emu/jjp_feed.c), a game played to its end."""
    from tests import test_pad2101_jjp_score_feed as J
    if not sys.platform.startswith("linux") or not shutil.which("gcc"):
        pytest.skip("the harness builds with gcc on Linux")
    hub, server = served
    hub.night.machines[0].update(name="The Godfather")
    exe = str(tmp_path / "jjp_feed_harness")
    subprocess.run(["gcc", "-O1", "-o", exe, J.HARNESS, "-lpthread"], check=True)
    rc, log = J._run(exe, tmp_path, "feed http://127.0.0.1:%d/scores\ntitle The Godfather 02.03\nport g 1\nlive\n"
                     % server.port, J.GAME)
    assert rc == 0 and "filled" in hub.filled, log
    assert [m["scores"] for m in hub.night.matches() if m["scores"]] == [[4000, 2500]]


def test_the_proc_games_own_sender_fills_a_match(served, tmp_path, monkeypatch):
    """The real mode runtime of the P-ROC games (tools/proc_modes: American Pinball, Dutch Pinball, Spooky's P-ROC)."""
    from tests import test_pad2101_spooky_score_feed as S
    monkeypatch.setenv("PAD_MODES_LOG", str(tmp_path / "padmodes.log"))
    proc = S._load("pad_padmodes_proc_t2340", os.path.join(S.MODES, "proc", "padmodes_proc.py"))
    proc.log_file = tmp_path / "padmodes.log"
    hub, server = served
    hub.night.machines[0].update(name="Rick and Morty")
    assert proc.make_feed(S._cfg(tmp_path, "feed http://127.0.0.1:%d/scores\ntitle Rick and Morty\nport r 1\nlive\n"
                                 % server.port)) is not None
    g = S._Game()
    rt = proc._runtime_class(S._Mode)(g, [], {})
    g.players, g.ball = [S._P(), S._P()], 1
    rt.evt_game_starting()
    g.players[0].score, g.players[1].score = 120000, 90000
    rt.evt_ball_ending()
    g.players = []
    rt.evt_game_ending()
    _wait(lambda: "filled" in hub.filled)
    assert [m["scores"] for m in hub.night.matches() if m["scores"]] == [[120000, 90000]]


def test_pinball_brothers_own_sender_shows_its_first_ball_and_fills_a_match(two, tmp_path):
    """The real feed of the Pinball Brothers games (tools/padvm/pb_feed.h), every post of a two-player game in turn."""
    from tests import test_pad2120_pb_score_feed as P
    if not sys.platform.startswith("linux") or not shutil.which("gcc"):
        pytest.skip("the harness builds with gcc on Linux")
    exe, sink = str(tmp_path / "pb_feed_harness"), P._Sink()
    subprocess.run(["gcc", "-O1", "-o", exe, P.HARNESS, "-lpthread"], check=True)
    try:
        rc, log = P._run(exe, tmp_path, "feed %s\ntitle Queen 2.1G\nport q 1\nlive\n" % sink.url, P.TWO_PLAYERS)
        posts = sink.json()
    finally:
        sink.close()
    assert rc == 0, log
    machine = two.machines[0]
    machine.update(name="Queen")
    m = two.current(machine["id"])
    seen = []
    for doc in posts:
        what, _got = two.take(A, doc)
        view = next(x for x in two.view()["matches"] if x["id"] == m["id"])
        seen.append((doc.get("event"), doc.get("players"), what, view["state"]))
    assert ("ball_start", 1, "live", "playing") in seen          # player 2 is not counted yet
    assert all(state == "playing" for event, _n, _w, state in seen if event), seen
    assert seen[-1] == (None, 2, "filled", "done") and m["scores"] == [40000, 31000]


@pytest.mark.parametrize("maker, name", [("ap", "Houdini"), ("bof", "Labyrinth"), ("cgc", "Medieval Madness"), ("dp", "Big Lebowski"),
                                         ("jjp", "Godfather"), ("pb", "Queen"), ("spooky", "Beetlejuice"),
                                         ("stern", "Godzilla")])
def test_every_makers_report_finds_its_machine_and_match(two, maker, name):
    """What each maker's Score feed says it sends, taken for a machine typed in by its short name."""
    from pinball_decryptor.plugins import proc_modes
    game = {"ap": "Houdini: Master of Mystery 21.10.25", "dp": "The Big Lebowski 1.4.3"}.get(maker)
    feed = proc_modes.score_feed(maker) if game else importlib.import_module(
        "pinball_decryptor.plugins.%s.score_feed" % maker)
    doc = dict(feed.SAMPLE, game_type="standard", challenge=None)
    if game:
        doc["game"] = game
    machine = two.machines[0]
    machine.update(name=name)
    m = two.current(machine["id"])
    live = dict(feed.LIVE_SAMPLE, game=doc["game"], event="ball_start", players=1, player=1, ball=1, scores=[0])
    assert two.take(A, live) == ("live", None) and two.live(m, two.next_up())["player"] == 1
    assert two.take(A, doc) == ("filled", m) and m["scores"] == doc["scores"]


def test_what_the_page_says_is_sent_along():
    """Every word of the TV page is one the app can send in its language."""
    with open(os.path.join(STATIC, "night", "night.js"), encoding="utf-8") as f:
        js = f.read()
    said = set(json.loads('"%s"' % s) for s in re.findall(r'"((?:[^"\\]|\\.)*)"', js))
    assert {t for t in PP.NIGHT_TEXT if t not in said} == set(PP.MOMENT_TEXT)     # static/js/core/moment.js says those
    asked = set(json.loads('"%s"' % s) for s in re.findall(r'\bt\("((?:[^"\\]|\\.)*)"', js))
    assert asked <= set(PP.NIGHT_TEXT)


@pytest.mark.parametrize("lang", ["de", "es", "fr"])
def test_the_page_is_translated(lang):
    with open(os.path.join(STATIC, "i18n", lang + ".json"), encoding="utf-8") as f:
        words = json.load(f)
    for text in PP.NIGHT_TEXT:
        assert words[text].count("{") == text.count("{"), text


# ------------------------------------------------------------------------------------------------ in the app
@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setattr(PH.PhoneHost, "port", 0)
    monkeypatch.setattr(PH.PhoneHost, "bind", "127.0.0.1")
    monkeypatch.setattr(PP, "home_networks", lambda *a: dict(LOCAL))
    monkeypatch.setattr(PP._Home.__init__, "__defaults__", (lambda: dict(LOCAL), 30.0))
    monkeypatch.setattr(machine_scan, "local_addresses", lambda: ["192.168.1.20"])
    monkeypatch.setattr(FW, "check", lambda *a: ("closed", True))
    monkeypatch.setattr(LH, "settings_path", lambda: str(tmp_path / "league_night.json"))
    with web_app(tmp_path, mfr="stern") as w:
        w.do = lambda what, *args: w.call("network.league_do", what, *args)
        w.night = lambda: w.state("network")["league"]
        yield w


def test_a_night_in_the_app(app, tmp_path):
    assert app.do("start") is False                             # nobody there yet; said, not raised
    assert app.do("add_players", ["Ann", "Bob"]) and app.do("add_machine", "Godzilla") and app.do("set_rounds", 1)
    assert app.do("start") and app.night()["on"]
    assert _wait(lambda: app.drain() or app.night()["link"])     # this computer's address is looked up in the background
    at = SimpleNamespace(port=int(re.search(r":(\d+)/night", app.night()["link"]).group(1)))
    assert _ask(at, "POST", "/scores", _report("Godzilla LE 1.17", [5, 9]), key=None)[0] == 204

    def over():
        app.drain()
        return app.night()["state"] == "done"
    assert _wait(over)
    assert len(app.night()["winners"]) == 1
    with open(tmp_path / "league_night.json", encoding="utf-8") as f:
        kept = json.load(f)
    assert kept["on"] is True and L.Night.load(kept["night"]).winners() == app.night()["winners"]
    assert json.loads(_ask(at, "GET", "/night/state", key=None)[1])["state"] == "done"
    app.do("turn", False)
    assert not app.night()["on"] and app.do("no_such_thing") is False


def test_a_spoiled_file_starts_an_empty_night(tmp_path, monkeypatch):
    path = tmp_path / "league_night.json"
    monkeypatch.setattr(LH, "settings_path", lambda: str(path))
    path.write_text('{"on": true, "night": {"version": 1}}', encoding="utf-8")
    on, night = LH._load()
    assert on is False and night.state == "setup" and (tmp_path / "league_night.json.bad").exists()


def test_the_makers_that_have_it_are_the_ones_with_a_score_feed():
    sys.path.insert(0, os.path.join(ROOT, "scripts"))
    try:
        import parity
    finally:
        sys.path.pop(0)
    with open(os.path.join(ROOT, "docs", "guide", "parity.md"), encoding="utf-8") as f:
        rows = {r.split("|")[1].strip(): [c.strip() for c in r.split("|")[2:-1]] for r in f if r.startswith("| ")}
    assert dict(parity.CORE_ROWS)["League night"] is not None
    league, feed = ({p for p, c in zip(rows["Feature"], rows[k]) if c == "✓"} for k in ("League night", "Score feed"))
    # PAD-2756: SAM's and Whitestar's go down a wire that only sends. Spike 1's relay answers too (PAD-2736)
    assert league and league == feed - {"SAM", "Whitestar"}
