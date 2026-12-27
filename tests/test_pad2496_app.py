"""PAD-2496, the app's side: the Levels, Awards and Characters of the Play options tab, and which titles get them."""
import os

import pytest

from pinball_decryptor.core import title_options as TO
from pinball_decryptor.plugins import title_store as TS

PARTS = ("handicap_levels", "handicap_ball_save", "awards", "characters", "character1", "character8")


def _port(key, start):
    return (sorted(f[:-5] for f in os.listdir(TS.store(key).ports_dir()) if f.startswith(start) and f.endswith(".json")) or [start])[-1]


@pytest.fixture(scope="module")
def MJ():
    return TS.checker()


@pytest.mark.parametrize("key,label,has", [
    ("jjp", "", PARTS), ("spooky", "rob_zombie", PARTS), ("spooky", "beetlejuice", PARTS), ("pb", "queen", PARTS),
    ("bof", "dune", PARTS), ("ap", "houdini", PARTS), ("dp", "big_lebowski", PARTS),
    ("dp", "AAIW", ("handicap_levels", "handicap_ball_save", "awards")),      # no list on its screen
    ("s1m", "GOT_LE", ("handicap_levels",)), ("cgm", "AFM", ("handicap_levels",)), ("pgm", "FH2", ("handicap_levels",))])
def test_a_title_gets_what_its_runtime_does(key, label, has):
    if label:
        label = _port(key, label)
    form = TS.form(key, label)
    assert tuple(k for k in PARTS if k in form) == has


def test_levels_are_kept_only_when_they_differ(MJ):
    form = TS.form("jjp", "")
    cfg = TO.put(MJ, form, {"handicap": "on"}, "handicap_levels", "60 75 90 115 130 150")
    rows = {r["key"]: r for r in TO.levels(MJ, form, cfg)}
    assert rows["handicap_levels"]["values"] == [60, 75, 90, 115, 130, 150]
    assert rows["handicap_ball_save"]["values"] == [0] * 6
    assert TO.put(MJ, form, cfg, "handicap_levels", "70 80 90 110 120 130")["handicap_levels"] == ""     # the app's own
    for key, bad in (("handicap_levels", "10 80 90 110 120 130"), ("handicap_ball_save", "1 2"),
                     ("character1", "A | flies | x"), ("awards", "best_hair")):
        with pytest.raises(ValueError):
            TO.put(MJ, form, {}, key, bad)
    with pytest.raises(ValueError):
        TO.put(MJ, TS.form("pgm", _port("pgm", "FH2")), {}, "handicap_ball_save", "0 0 0 1 2 3")


def test_awards_and_characters_say_what_they_need(MJ):
    form = TS.form("jjp", "")
    got = lambda cfg: {o["key"]: o for o in TO.offered(MJ, form, cfg)}                      # noqa: E731
    o = got({"awards": "modes_won: MODE MASTER"})
    assert o["awards"]["needs"] == "coop" and not o["awards"]["rows"]
    rows = {r["key"]: r for r in o["awards"]["awards"]["rows"]}
    assert (rows["modes_won"]["on"], rows["modes_won"]["words"], rows["points"]["on"]) == (True, "MODE MASTER", False)
    assert [c["name"] for c in o["characters"]["characters"]["rows"]] == ["THE CLOCK", "THE ACE", "THE STAR", "THE GUARD"]
    o = got({"coop": "teams", "characters": "on", "character1": "ZED | none |", "character2": "A | flies |"})
    assert not o["characters"]["needs"] and "character2" in o["characters"]["part_problem"]
    assert [c["name"] for c in o["characters"]["characters"]["rows"]] == ["ZED"]


def test_the_tab_saves_several_lines_or_none(tmp_path, monkeypatch):
    from pinball_decryptor.core import preview
    from tests.webui_harness import web_app
    monkeypatch.setattr(preview, "enabled", lambda feature: feature == "modes")
    monkeypatch.setenv("PAD_PB_MODES_DIR", str(tmp_path / "modes"))
    SM = TS.store("pb")
    label = _port("pb", "queen")
    monkeypatch.setattr(SM, "label_for_card", lambda path: label if path else "")
    with web_app(tmp_path, mfr="pb") as w:
        w.call("ui.set", "extract", "input", str(tmp_path / "card"))
        w.call("ui.select_tab", "titleopts")
        assert w.call("titleopts.set_option", "awards", "on")
        note = {o["key"]: o["note"] for o in w.state("titleopts")["options"]}
        assert "Co-op play" in note["awards"]
        assert w.call("titleopts.set_options", {"coop": "on", "characters": "on", "character1": "ZED | mode_save | Hi"})
        cfg = SM.read_title(label)
        assert (cfg["coop"], cfg["character1"], cfg["awards"]) == ("on", "ZED | mode_save | Hi", "on")
        assert not w.call("titleopts.set_options", {"character1": "AMY | none |", "character2": "x | nope |"})
        assert SM.read_title(label)["character1"] == "ZED | mode_save | Hi" and w.state("titleopts")["error"]
