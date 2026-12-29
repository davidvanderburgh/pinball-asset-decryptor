"""PAD-2619: a Twitch vote counts down on a ring, the lead is marked, a tie is drawn in sight and the winner has the page for a
moment.  Here: what core/twitch_votes.py tells the page, that the machines are told nothing new, and the page's timing
(static/js/core/voteshow.js)."""

import json
import random
import re
import shutil
from pathlib import Path

import pytest

from pinball_decryptor.core import twitch_votes as TV
from tests.test_pad2471_shell_motion import JS, STATIC, read, run
from tests.test_pad2555_twitch_votes import Table

needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="needs Node.js")


def ended(*votes, **settings):
    """A table whose vote got *votes* (a choice each) and is over."""
    t = Table(**settings)
    t.opened()
    for who, choice in enumerate(votes):
        assert t.r.vote(who, choice)
    t.wait(t.kept["seconds"])
    return t


def test_the_page_gets_the_time_left_and_the_length_the_vote_opened_with():
    t = Table()
    assert (t.r.view()["seconds"], t.r.view()["left_ms"], t.r.view()["tied"]) == (0, 0, [])
    t.opened()
    t.now += 7.25
    assert (t.r.view()["seconds"], t.r.view()["left_ms"]) == (30, 22750)
    t.kept["seconds"] = 60                                  # changed in the middle of the vote: this one stays as it was
    assert (t.r.view()["seconds"], t.r.view()["left_ms"]) == (30, 22750)
    t.now += 100                                            # over, the machine has not spoken yet
    assert t.r.view()["state"] == "open" and t.r.view()["left_ms"] == 0


def test_a_tie_says_between_whom_and_the_last_votes_keep_it():
    t = ended(1, 3, 2, 3, 1)
    v = t.r.view()
    names = [n for n, _v in v["opts"]]
    assert v["state"] == "won" and v["tied"] == [1, 3] and v["win"] in v["tied"]
    other = next(i for i in v["tied"] if i != v["win"])
    assert v["results"][0]["name"] == names[v["win"] - 1] and v["results"][0]["tied"] == [names[other - 1]]
    t.ask(done={"id": v["id"], "ok": True, "why": ""})
    t.wait(8)
    v = t.r.view()
    assert v["state"] == "idle" and v["tied"] == [] and v["results"][0]["tied"] == [names[other - 1]]


def test_a_clear_win_and_no_votes_are_no_tie():
    v = ended(1, 2, 2).r.view()
    assert v["win"] == 2 and v["tied"] == [] and v["results"][0]["tied"] == []
    v = ended().r.view()
    assert v["state"] == "none" and v["tied"] == [] and v["results"][0]["tied"] == []


def test_the_draw_is_still_fair():
    b = TV.Ballot([("mode 0", "A"), ("mode 1", "B"), ("mode 2", "C")])
    for who, choice in enumerate((1, 3)):
        b.vote(who, choice)
    assert b.leaders() == [0, 2] and {b.winner(random.Random(i)) for i in range(40)} == {0, 2}


def test_the_machine_is_told_nothing_new():
    """C code on every machine reads this answer."""
    t = Table()
    assert set(t.opened()) == {"id", "state", "left", "votes", "opts"}
    t.r.vote(1, 1)
    t.r.vote(2, 2)
    out = t.wait(30)
    assert set(out) == {"id", "state", "left", "votes", "opts", "win", "do"}
    assert set(t.ask(done={"id": out["id"], "ok": True, "why": ""})) == {"id", "state", "left", "votes", "opts", "win"}


@needs_node
def test_who_leads_and_when_the_lead_changes_hands():
    looks = [[0, 0, 0], [1, 0, 0], [1, 1, 0], [2, 1, 0], [2, 2, 0], [2, 3, 0], [2, 3, 0], [2, 3, 4]]
    got = run({"V": "voteshow.js"}, """
      const out = []; let was = {};
      for (const n of %s) { const l = V.lead(n.map((x, i) => ['c' + i, x])); was = V.follow(was, l); out.push([l.first, l.tied, was.took]); }
      console.log(JSON.stringify(out));""" % json.dumps(looks))
    assert got == [[[], False, -1], [[0], False, -1], [[0, 1], True, -1], [[0], False, -1], [[0, 1], True, -1], [[1], False, 1],
                   [[1], False, -1], [[2], False, 2]]


@needs_node
def test_the_ring_runs_on_unless_the_apps_clock_is_really_elsewhere():
    got = run({"V": "voteshow.js"}, """console.log(JSON.stringify([V.share(7500, 30), V.share(99999, 30), V.share(-5, 30), V.share(5, 0),
      V.endsAt(0, 1000, 15000), V.endsAt(16000, 2000, 13700), V.endsAt(16000, 2000, 14390), V.endsAt(16000, 2000, 9000)]));""")
    assert got == [0.25, 1, 0, 0, 16000, 16000, 16000, 11000]


@needs_node
def test_the_draw_visits_every_tied_choice_and_stops_on_the_winner():
    got = run({"V": "voteshow.js"}, """const out = [];
      for (const tied of [[1, 3], [1, 2, 3], [1, 2, 3, 4]]) for (const w of tied) out.push([tied, w, V.drawSteps(tied, w)]);
      console.log(JSON.stringify([out, V.drawSteps([], 1), V.drawSteps([2], 2)]));""")
    assert len(got[0]) == 9 and got[1:] == [[], []]
    for tied, win, steps in got[0]:
        assert steps[-1]["at"] == win and {s["at"] for s in steps} == set(tied)
        assert all(a["at"] != b["at"] and a["ms"] <= b["ms"] for a, b in zip(steps, steps[1:]))
        assert 1150 < sum(s["ms"] for s in steps) < 1250


@needs_node
def test_the_moment_comes_once_and_only_where_the_vote_was_seen():
    got = run({"V": "voteshow.js"}, """
      const here = { open: 0, shown: 0 }, late = { open: 0, shown: 0 };
      console.log(JSON.stringify([[[7, 'open'], [7, 'open'], [7, 'won'], [7, 'won'], [0, 'idle'], [8, 'open'], [8, 'none'], [9, 'open'],
        [9, 'won']].map(([i, s]) => V.momentDue(here, i, s)), V.momentDue(late, 7, 'won')]));""")
    assert got == [[False, False, True, False, False, False, False, False, True], False]


@needs_node
def test_every_built_in_choice_has_its_dots():
    names = [n for n in re.findall(r'"([A-Z0-9% ]{6,})"\)', read(Path(TV.__file__)))]
    assert "10% MORE POINTS" in names and "LIGHTS OUT" in names
    assert run({"D": "dots.js"}, "console.log(JSON.stringify(%s.flatMap((n) => D.missing(n))));" % json.dumps(names)) == []


def test_the_moment_leaves_the_page_usable_and_says_how_a_tie_was_settled():
    page, css = read(JS / "tabs" / "twitch.js"), read(STATIC / "css" / "tabs" / "network.css")
    assert re.search(r"\.tw-moment \{[^}]*pointer-events: none", css) and ".focus()" not in page
    assert 'role="status"' in page and "PAD drew the winner at random." in page and "Drawn from a tie" in page
