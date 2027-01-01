"""PAD-2801: the recommended health beside each round's in the Split Flipper Battle's "The fight" card."""
import copy
import os
import shutil
import subprocess
import sys
import threading
import types

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

from pinball_decryptor.core import battle_health as BH  # noqa: E402
from pinball_decryptor.plugins.stern import split_battle as SB  # noqa: E402
from pinball_decryptor.webui.tabs import playopts as PO  # noqa: E402

with open(os.path.join(ROOT, "tools", "spike2_emu", "modes", "sdk", "ports", "godzilla_pro-1.17.port"), encoding="utf-8") as f:
    PORT = f.read()
M = 400


def cfg(**kw):
    """The app's battle with every round alike: a minute, one ball, all shots lit, one 2x."""
    row = dict(seconds=60, lit="all", balls=1, add_balls=0, bonus=1, bonus3=0, bonus4=0)
    row.update(kw.pop("row", {}))
    c = SB.defaults("godzilla_pro", PORT)
    c.update(rounds=[dict(row) for _ in range(9)], n_rounds=3, min_rounds=3, damage=1)
    c.update(kw)
    return SB.clean(c)


def rec(c, tour=False, matches=M, **kw):
    return BH.recommend(SB.health_fight(c, PORT, tour), matches=matches, **kw)


def one(**kw):
    return rec(cfg(**kw))["single"]


@pytest.fixture(scope="module")
def plain():
    return one()


@pytest.mark.parametrize("more", [
    {"row": {"seconds": 120}}, {"row": {"balls": 4}}, {"row": {"add_balls": 3, "add_at": 10}},
    {"row": {"bonus": 0, "bonus4": 3}}, {"damage": 3}, {"n_rounds": 5, "min_rounds": 5}])
def test_what_does_more_damage_needs_more_health(plain, more):
    assert one(**more) > plain * 1.1


def test_fewer_lit_shots_need_less():
    assert one(row={"lit": "rotate", "count": 1, "every": 5, "bonus": 0}) < one(row={"bonus": 0})


def test_a_shots_own_damage_counts(plain):
    c = cfg()
    shot = c["sides"][0]["shots"][0]
    assert one(harm_var=True, shot_harm={shot: 20}) > plain
    assert one(harm_var=False, shot_harm={shot: 20}) == plain


def test_whose_shots_count(plain):
    c = cfg()
    few = copy.deepcopy(c["sides"])
    few[1]["shots"] = few[1]["shots"][:1]
    got = one(sides=few)
    assert got != plain and 0.4 * plain < got < 2 * plain


def test_normal_sums_fit_every_number_of_rounds():
    five = rec(cfg(n_rounds=5, min_rounds=2), matches=1000)
    assert len(five["rounds"]) == 5 and len(five["ko"]) == 4
    assert sum(five["rounds"]) == five["single"]
    for n in (2, 3, 4):
        alone = rec(cfg(n_rounds=n, min_rounds=n), matches=1000)["single"]
        assert sum(five["rounds"][:n]) == pytest.approx(alone, rel=0.08, abs=2)


def test_a_tournament_round_has_its_own():
    c = cfg(tournament=True)
    got = rec(c, tour=True)
    assert len(got["rounds"]) == SB.tour_of(c)["n_rounds"] == len(got["ko"])
    normal = rec(cfg())
    assert got["single"] < normal["single"]


def test_it_aims_at_15_to_20_percent():
    got = rec(cfg(n_rounds=1, min_rounds=1), matches=1500)
    assert 0.13 <= got["ko"][0] <= 0.23


def test_the_last_point_is_a_knockout():
    """35 health is seven hits of 5: the seventh ends it."""
    need = BH._needs([[50, 0, 0]] * 7, (0, 0), 10000)
    assert need == pytest.approx(350)
    hits = [(([[50, 0, 0]] * 7, (0, 0)), ([], (0, 0)))] * 20
    health, share = BH._close(hits, 10000, 1.0)
    assert health % 10 == 0 and share == (1.0 if health <= 350 else 0.0)


def test_same_settings_same_numbers():
    assert rec(cfg()) == rec(cfg())


def test_health_itself_does_not_matter():
    assert SB.health_fight(cfg(), PORT) == SB.health_fight(cfg(health=7, health_var=True, round_health=[9] * 9), PORT)


def test_nothing_to_hit_gives_no_number():
    c = cfg()
    assert rec(dict(c, sides=[dict(s, shots=[]) for s in c["sides"]])) is None


def test_more_than_a_field_takes_is_said():
    got = rec(cfg(damage=50, row={"seconds": 180, "balls": 4, "bonus": 0, "bonus4": 4}))
    assert got["capped"] and max(got["rounds"] + [got["single"]]) == 1000


def test_it_stops_when_asked():
    with pytest.raises(BH.Stopped):
        rec(cfg(), stop=lambda: True)


# ---- the app's call

def tab(c):
    t = types.SimpleNamespace(cfg=c, _health_known={}, _health_asked={}, _health_lock=threading.Lock())
    t.ctx = types.SimpleNamespace(loop=types.SimpleNamespace(call=lambda fn: fn()))
    t._project, t._battle_game = lambda: "p", lambda _p: ("godzilla_pro", PORT)
    t._battle_fight = lambda v: PO.PlayOptionsTab._battle_fight(t, v)
    t.ask = lambda v="normal": PO.PlayOptionsTab.battle_health(t, v)
    return t


@pytest.fixture
def page(monkeypatch):
    t = tab(cfg())
    monkeypatch.setattr(SB, "load", lambda *_a: t.cfg)
    return t


def test_the_call_answers_and_remembers(page, monkeypatch):
    asked = []
    monkeypatch.setattr(BH, "recommend", lambda f, stop=None: asked.append(f["tour"]) or {"rounds": [len(asked)]})
    assert page.ask() == {"rounds": [1]} == page.ask()
    assert page.ask("tour") == {"rounds": [2]} and asked == [False, True]
    for d in range(1, PO.HEALTH_KEPT + 5):
        page.cfg = cfg(damage=d)
        page.ask()
    assert len(page._health_known) == PO.HEALTH_KEPT


def test_a_newer_setting_stops_the_older_one(page, monkeypatch):
    def slow(_f, stop=None):
        assert not stop()
        page.cfg = cfg(damage=9)
        page._battle_fight("tour")
        assert not stop()                       # the tournament's question is another one
        page._battle_fight("normal")
        assert stop()
        raise BH.Stopped()
    monkeypatch.setattr(BH, "recommend", slow)
    assert page.ask() == {"stale": True} and not page._health_known


def test_no_number_is_said_as_none(page, monkeypatch):
    monkeypatch.setattr(BH, "recommend", lambda f, stop=None: None)
    assert page.ask() == {"none": True}
    page._battle_game = lambda _p: ("", "")
    assert page.ask() == {"none": True}


def test_the_page_shows_it_read_only_and_never_sets_it():
    with open(os.path.join(ROOT, "pinball_decryptor", "webui", "static", "js", "tabs", "battle_page.js"), encoding="utf-8") as f:
        js = f.read()
    body = js[js.index("function Recommended("):js.index("function HealthNote(")]
    assert "readOnly" in body and "onCommit" not in body and "set(" not in body
    assert js.count("<${Recommended} ") == 2    # beside the one health, and beside each round's
    key = js[js.index("const healthKey"):js.index("function useHealth(")]
    assert "health" not in key.split("JSON.stringify")[1]      # typing a health asks nothing again


# ---- against the machine's own rules

@pytest.mark.skipif(not sys.platform.startswith("linux") or not shutil.which("gcc"), reason="the machine's modes build with gcc on Linux")
def test_the_machines_rules_agree(tmp_path):
    env = dict(os.environ, PYTHONPATH=os.path.join(ROOT, "scripts"))
    r = subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "check_pad2801.py"), "his tour", "ability shield",
                        "ally ko"], capture_output=True, text=True, env=env, timeout=600)
    assert r.returncode == 0, r.stdout + r.stderr
