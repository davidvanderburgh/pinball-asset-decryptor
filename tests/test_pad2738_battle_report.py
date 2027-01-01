"""PAD-2738: what the battle's bot reports, how a run is shared out, and a fighter's own power bar on the real rules."""
import os
import re
import sys
import types

import pytest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "scripts"))
from pinball_decryptor.core import battle_bot as BT  # noqa: E402
from pinball_decryptor.core import mode_bot_run as MR  # noqa: E402
from pinball_decryptor.webui import battle_bot as WB  # noqa: E402

NORMAL = [
    (100, "full health 40.0, a lit hit 1.0, 15.0 damage fills the power bar, 0 shot(s) with their own"),
    (200, "player 1 picks GAMERA (ROAR blast 5)"), (300, "player 2 picks GYAOS (SHIELD shield 10)"),
    (1000, "round 1 - 60 s, all lit"), (3000, "GYAOS loses 1.0 (a lit hit) - health 40.0 / 39.0"),
    (4000, "GYAOS loses 3.0 (a bonus hit) - health 40.0 / 36.0"), (61000, "round 1 over - the ball drains and comes back"),
    (70000, "round 2 - 60 s, all lit"), (71000, "player 1 fires ROAR (blast 5)"),
    (71001, "GYAOS loses 2.0 (blast) - health 40.0 / 34.0"), (90000, "GAMERA loses 30.0 (a lit hit) - health 10.0 / 34.0"),
    (100000, "GAMERA loses 10.0 (a lit hit) - health 0.0 / 34.0"), (100001, "the fight is over - every ball drains"),
    (100002, "the end (the last round is over) - health 0.0 / 34.0, player 2 wins")]
TOUR = [
    (0, "tournament round 1 - GAMERA vs GYAOS, health 20.0"), (1000, "round 1 - 60 s, all lit"),
    (5000, "GYAOS loses 5.0 (a lit hit) - health 20.0 / 15.0"), (61000, "round 1 goes to player 1 (wins 1-0)"),
    (61001, "tournament round 2 - GAMERA vs ZIGRA, health 30.0"), (62000, "round 2 - 60 s, all lit"),
    (63000, "GAMERA loses 15.0 (a lit hit) - health 15.0 / 30.0"), (122000, "round 2 goes to player 2 (wins 1-1)"),
    (122001, "the tournament is a draw"), (122002, "the end (every round is played) - health 15.0 / 30.0, player 2 wins")]


def match(lines, tour=False):
    m = BT.Match(tour)
    for ms, text in lines:
        m.feed(ms, text)
    return m


def test_a_normal_match_is_read():
    m = match(NORMAL)
    assert m.whole() and m.winner == 1
    r = BT.Report(BT.options(1))
    r.add(1, m)
    s = r.state()
    assert [x["left"] for x in s["rounds"]] == [[100.0, 90.0], [0.0, 85.0]]
    assert s["rounds"][1]["zero"] == 1 and s["rounds"][1]["zero_at"] == 30.0
    assert s["wins"] == [0, 1] and s["fires"] == [{"who": 0, "name": "ROAR", "n": 1}]
    assert [h["why"] for h in s["harm"]] == ["Lit shots", "2x, 3x and 4x shots", "Blast"]


def test_a_tournament_round_has_its_own_health_and_fighters():
    m = match(TOUR, True)
    assert m.whole() and m.winner is None
    r = BT.Report(BT.options(1, "tour"))
    r.add(1, m)
    s = r.state()
    assert [x["left"] for x in s["rounds"]] == [[100.0, 75.0], [50.0, 100.0]] and s["draws"] == 1
    assert {(f["name"], f["n"], f["won"]) for f in s["fighters"]} == {("GAMERA", 2, 1), ("GYAOS", 1, 0), ("ZIGRA", 1, 1)}


def test_what_is_asked_for_is_made_whole():
    assert BT.options("x", "tour", ["good"], can_tour=False) == {"matches": 20, "version": "normal", "skills": ["good", "average"]}
    assert BT.options(9999)["matches"] == BT.MATCHES_MAX


class Game:
    """A helper that plays: each look hands over a match's lines; *cut* matches end before their ending."""

    def __init__(self, cut=0):
        self.asked, self.cut, self.error, self.logs, self.over, self.step = [], cut, "", [], None, ("", -1)

    def tell(self, s):
        self.asked.append(s.split(" {")[0])

    def look(self):
        lines = NORMAL[:6] if self.cut else NORMAL
        self.cut -= bool(self.cut)
        self.logs, self.over = [(ms, "battle", t) for ms, t in lines], 0


def run(game, matches=3):
    opts = BT.options(matches)
    job = {"opts": opts, "cfg": {"title": "B"}, "shots": [("Ramp", 1)], "rounds": 2}
    left = list(range(1, matches + 1))
    numbers = types.SimpleNamespace(take=lambda: left.pop(0) if left else None, back=left.append, done=lambda n: None)
    report = BT.Report(opts)
    WB.play(game, numbers, job, report, lambda n, w: None, lambda r: None)
    return report


def test_every_match_is_played_and_reported():
    g = Game()
    assert len(run(g)) == 3
    assert g.asked == ["battle", "battle go 1", "battle go 2"]


def test_a_match_cut_short_is_played_again():
    g = Game(cut=1)
    assert len(run(g, 1)) == 1 and g.asked == ["battle", "battle go 0"]


def test_a_match_the_ball_ended_is_not_whole():
    cut = NORMAL[:7] + [(62000, "the end (the ball drained for good) - health 40.0 / 36.0, player 1 wins")]
    assert match(NORMAL).whole() and not match(cut).whole()


def test_a_battle_that_never_ends_is_said():
    with pytest.raises(MR.BotError):
        run(Game(cut=99), 1)


# ---- the machine's own rules, compiled for the desk
@pytest.fixture(scope="module")
def desk(tmp_path_factory):
    import battle_desk as D
    try:
        exe = D.build(D.wsl_path(str(tmp_path_factory.mktemp("desk") / "desk")))
    except (OSError, RuntimeError) as e:
        pytest.skip("no C compiler: %s" % str(e)[-80:])
    return D, exe


def battle(D, own):
    sb, port, masks = D.shot_masks()
    d = sb.defaults("godzilla_pro", port)
    d = sb.set_path(sb.set_path(d, "on", True), "power_fill", 20)
    d["fighters"] = [s[:1] for s in d["fighters"]]
    for s in d["fighters"]:
        s[0]["ability"] = dict(s[0]["ability"], kind="drain", value=0)
    if own:
        d = sb.set_path(sb.set_path(d, "fighters.0.0.power_own", True), "fighters.0.0.power_fill", own)
    return D.cfg_of(d, sb, masks)


def test_a_fighter_with_its_own_number_fills_at_it(desk):
    D, exe = desk

    def needs(own):
        lines = D.play(exe, battle(D, own), 40, verbose=True)[2]
        done, out = [0.0, 0.0], [[], []]
        for ln in lines:
            m = re.search(r"battle: (.+) loses ([\d.]+) \(a .* hit\)", ln)
            if m:
                done[0 if m[1] == "KING GHIDORAH" else 1] += float(m[2])
            m = re.search(r"player (\d)'s power is full", ln)
            if m:
                k = int(m[1]) - 1
                out[k].append(done[k])
                done[k] = 0.0
        return out
    mine, theirs = needs(10)
    assert mine and theirs and min(mine) == 10.0 and min(theirs) == 20.0        # 5 a hit
    mine, _theirs = needs(None)
    assert min(mine) == 20.0
