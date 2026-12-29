"""PAD-2614: a knockout's winner travels along the line to the next round, in the app and on the TV page.  Here: who travels
between two drawings of the bracket (static/js/core/bracketmove.js moves), over nights that core/league.py plays."""

import json
import shutil

import pytest

from pinball_decryptor.core import phone_page as PP
from tests.test_pad2340_league import _night
from tests.test_pad2471_shell_motion import JS, STATIC, read, run

needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="needs Node.js")


def _start(players):
    n = _night(players, ["Godzilla", "Deadpool"], "knockout")
    n.start()
    return n


def _look(n):
    return json.loads(json.dumps(n.view()["bracket"]))


def _win(n, r, i, first=True):
    names = [p["name"] for p in n.view()["bracket"][r][i]["players"]]
    m = next(m for m in n.matches() if not m["scores"] and {n.player(p)["name"] for p in m["players"]} == set(names))
    winner = names[0 if first else 1]
    n.type_scores(m["id"], [9 if n.player(p)["name"] == winner else 5 for p in m["players"]])
    return winner, m


def _moves(*looks):
    """moves() between each drawing and the next."""
    return run({"B": "bracketmove.js"}, "const l = %s;\nconsole.log(JSON.stringify(l.slice(1).map((now, k) => B.moves(l[k], now)"
               ".map((m) => [m.r, m.i, m.wave, m.j]))));" % json.dumps(looks))


@needs_node
def test_every_winner_with_a_next_round_travels_once():
    n = _start(8)
    looks = [None, _look(n)]
    for r, i in ((0, 0), (0, 1), (0, 2), (0, 3), (1, 0), (1, 1), (2, 0)):
        _win(n, r, i, first=i % 2 == 0)
        looks.append(_look(n))
    got = _moves(*looks)
    assert got[0] == []                                                        # the page has just been opened
    assert [[m[:3] for m in g] for g in got[1:]] == [[[r, i, 0]] for r, i in ((0, 0), (0, 1), (0, 2), (0, 3), (1, 0), (1, 1))] + [[]]
    assert _moves(looks[-1], looks[-1]) == [[]]


@needs_node
def test_results_that_come_together():
    n = _start(8)
    a = _look(n)
    _win(n, 0, 0)
    _win(n, 0, 1)
    b = _look(n)
    _win(n, 1, 0)
    assert [m[:3] for m in _moves(a, b)[0]] == [[0, 0, 0], [0, 1, 0]]
    # the one who won both goes on from where the first trip ends
    assert [m[:3] for m in _moves(a, _look(n))[0]] == [[0, 0, 0], [0, 1, 0], [1, 0, 1]]


@needs_node
def test_a_new_draw_moves_nobody_and_a_bye_is_no_trip():
    five = _look(_start(5))
    assert any(t["bye"] for t in five[0])
    renamed = json.loads(json.dumps(five))
    renamed[0][0]["players"][0]["name"] = "Someone else"
    assert _moves(five, renamed, _look(_start(8))) == [[], []]


@needs_node
def test_a_corrected_result_sends_the_other_one():
    n = _start(8)
    empty = _look(n)
    winner, m = _win(n, 0, 0)
    a = _look(n)
    n.type_scores(m["id"], [5 if n.player(p)["name"] == winner else 9 for p in m["players"]])
    b = _look(n)
    assert b[1][0]["players"][0]["name"] != winner
    n.clear_scores(m["id"])
    assert _moves(a, b) == [[[0, 0, 0, 1]]]
    assert _moves(b, _look(n)) == [[]] and _look(n)[1] == empty[1]             # taken back: the name just goes


@needs_node
def test_a_trip_follows_the_drawn_line():
    got = run({"B": "bracketmove.js"}, "console.log(JSON.stringify(B.corners({x: 0, y: 10, w: 100, h: 40}, {x: 120, y: 80, w: 100, h: 40}, 120)));")
    assert got == [[100, 30], [110, 30], [110, 100], [120, 100]]


def test_both_pages_load_it_and_the_tv_has_time_for_it():
    source = read(JS / "core" / "bracketmove.js")
    assert "import " not in source.split("*/")[-1].replace("This file imports nothing", "")
    assert "bracketmove.js" in PP.SHARED
    assert 'from "./bracketmove.js"' in read(STATIC / "night" / "night.js")
    assert 'from "../core/bracketmove.js"' in read(JS / "tabs" / "league.js")
    # all trips and the fading line are over before the round's moment (night.js settle: COUNT + 600)
    assert "export const HOP = 1000, ALL = 1300, FADE = 300;" in source and "const COUNT = 1200;" in read(STATIC / "night" / "night.js")
    # the trip's layer is a span at the end of the bracket: the last round has to stay the last of its kind
    for css in (STATIC / "night" / "night.css", STATIC / "css" / "tabs" / "network.css"):
        assert "level:not(:last-child)" not in read(css) and "level:not(:last-of-type)" in read(css)
