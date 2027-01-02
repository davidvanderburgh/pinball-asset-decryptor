"""PAD-2078 round 28: a fighter's own ability, power bar, size and special move in the Battle Tournament."""
import json
import os
import re
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))

from pinball_decryptor.plugins.stern import split_battle as SB

PORT = open(os.path.join(os.path.dirname(__file__), "..", "tools", "spike2_emu", "modes", "sdk", "ports",
                         "godzilla_pro-1.17.port"), encoding="utf-8").read()
MASKS = dict(SB.port_shots(PORT))


def battle(*sets):
    cfg = SB.set_path(SB.set_path(SB.defaults("godzilla_pro", PORT), "on", True), "tournament", True)
    for path, value in sets:
        cfg = SB.set_path(cfg, path, value)
    return cfg


def tour(cfg, side=0, index=0):
    return SB.fighter_of(cfg["fighters"][side][index], True)


def lines(cfg):
    return [x for x in SB.cfg_text(cfg, MASKS).splitlines() if re.match(r"tour (fkind|fsize|fpower|special) ", x)]


def test_both_versions_match_until_one_is_changed():
    cfg = battle(("fighters.0.0.ability.kind", "freeze"), ("fighters.0.0.ability.value", 5), ("fighters.0.0.size", 130))
    for side in cfg["fighters"]:
        for f in side:
            assert f["tour"] == {} and SB.fighter_of(f, True) == SB.fighter_of(f) and "tour" not in SB.fighter_of(f)
    assert lines(cfg) == [] and cfg["tour_set"] == {}


def test_only_the_changed_value_stops_following_the_normal_battle():
    cfg = battle(("fighters.0.0.ability.kind", "freeze"), ("tour.fighters.0.0.ability.value", 2))
    assert cfg["tour_set"] == {}                                # the fight numbers still follow too
    cfg = SB.set_path(cfg, "fighters.0.0.size", 140)
    cfg = SB.set_path(cfg, "fighters.0.0.ability.name", "ICE")
    assert tour(cfg)["size"] == 140 and tour(cfg)["ability"] == {"name": "ICE", "kind": "freeze", "value": 2}
    assert cfg["fighters"][0][0]["ability"]["value"] != 2 and tour(cfg, 0, 1) == SB.fighter_of(cfg["fighters"][0][1])


def test_the_normal_number_can_be_stepped_past_the_tournaments():
    cfg = battle(("fighters.0.0.size", 110), ("tour.fighters.0.0.size", 120))
    for v in (115, 120, 125):
        cfg = SB.set_path(cfg, "fighters.0.0.size", v)
    assert tour(cfg)["size"] == 120 and cfg["fighters"][0][0]["size"] == 125
    cfg = SB.set_path(cfg, "tour.fighters.0.0.size", 125)       # set back by hand: it follows again
    assert cfg["fighters"][0][0]["tour"] == {}


@pytest.mark.parametrize("field, value, line", [
    ("ability.kind", "heal", "tour fkind 1 1 heal "), ("ability.name", "roar", "|"), ("size", 60, "tour fsize 1 1 60"),
    ("sprite.hold", 4, "tour special 1 1 4000 1"), ("sprite.shake", False, "tour special 1 1 2000 0")])
def test_each_field_reaches_the_card(field, value, line):
    cfg = battle(("tour.fighters.0.0." + field, value))
    got = lines(cfg)
    assert len(got) == 1 and line in got[0]
    if field == "ability.name":
        assert " ROAR|" in got[0]
    if field == "ability.kind":                                 # the new kind's own default number, as in the normal battle
        assert tour(cfg)["ability"]["value"] == SB.ABILITIES["heal"][2][2]
    assert lines(SB.set_path(cfg, "tour.fighters.0.0", None)) == []


def test_the_power_bar_number():
    cfg = battle(("tour.fighters.0.0.power_own", True), ("tour.fighters.0.0.power_fill", 12.5))
    assert lines(cfg) == ["tour fpower 1 1 125"] and not cfg["fighters"][0][0]["power_own"]
    cfg = battle(("fighters.0.0.power_own", True), ("fighters.0.0.power_fill", 80), ("tour.fighters.0.0.power_own", False))
    assert lines(cfg) == ["tour fpower 1 1 0"]                  # 0: the battle's own default
    assert lines(SB.set_path(cfg, "tour.fighters.0.0.power_own", True)) == []


def test_the_shared_lines_come_before_the_tournaments():
    """The engine starts the tournament's fighters as the normal ones at the first "tour" line."""
    text = SB.cfg_text(battle(("tour.fighters.1.0.size", 90)), MASKS).splitlines()
    first = next(i for i, x in enumerate(text) if x.startswith("tour "))
    assert not [x for x in text[first:] if re.match(r"(fighter|fsize|fpower|special) ", x)]


def test_no_tournament_no_lines():
    assert lines(SB.set_path(battle(("tour.fighters.0.0.size", 90)), "tournament", False)) == []


@pytest.mark.parametrize("path, value", [
    ("tour.fighters.0.0.name", "X"), ("tour.fighters.0.0.picture", "x"), ("tour.fighters.0.99.size", 90),
    ("tour.fighters.2.0.size", 90), ("tour.fighters.0", None), ("tour.fighters", []), ("tour.fighters.0.0", {"size": 90}),
    ("tour.fighters.0.0.size", None), ("tour.fighters.0.0.ability", {}), ("tour.fighters.0.-1.size", 90)])
def test_nothing_else_of_a_fighter_is_the_tournaments(path, value):
    with pytest.raises(SB.BattleError):
        SB.set_path(battle(), path, value)


def test_values_are_kept_in_range_and_rubbish_is_dropped():
    f = SB.clean_fighter({"ability": {"kind": "freeze"}, "tour": {
        "size": 9999, "hold": "x", "ability": {"kind": "nope"}, "power": 3, "name": "NO", "ability_name": "  "}})
    assert f["tour"] == {"size": SB.FIGHTER_SIZE[1], "hold": SB.SPECIAL_HOLD_DEFAULT}
    assert SB.clean_fighter(f) == f
    assert SB.clean_fighter({"tour": [1]})["tour"] == {}


def test_settings_saved_before_it_load_and_a_file_carries_it(tmp_path):
    cfg = battle(("tour.fighters.0.0.size", 90))
    old = json.loads(json.dumps(battle()))
    for side in old["fighters"]:
        for f in side:
            del f["tour"]
    assert SB.clean(old) == battle()
    dst = str(tmp_path / "x.padbattle")
    SB.export_file(str(tmp_path), cfg, dst)
    import zipfile
    got = json.loads(zipfile.ZipFile(dst).read("battle.json"))["settings"]
    assert SB.clean(got)["fighters"] == cfg["fighters"]


def test_back_to_the_normal_fight_settings_leaves_the_fighters():
    cfg = SB.set_path(battle(("tour.health", 50), ("tour.fighters.0.0.size", 90)), "tour", None)
    assert cfg["tour_set"] == {} and tour(cfg)["size"] == 90


def test_the_recommended_health_reads_the_picked_version():
    cfg = battle(("fighters.0.0.ability.kind", "freeze"), ("fighters.0.0.ability.value", 5),
                 ("tour.fighters.0.0.ability.value", 2), ("tour.fighters.0.0.power_own", True),
                 ("tour.fighters.0.0.power_fill", 7))
    normal, t = (SB.health_fight(cfg, PORT, x)["fighters"] for x in (False, True))
    assert normal[0][0][:2] == ("freeze", 5) and t[0][0] == ("freeze", 2, 70) and normal[0][0][2] != 70
    assert normal[0][1:] == t[0][1:] and normal[1] == t[1]


def test_the_preview_draws_the_picked_versions_size(tmp_path):
    import types
    from pinball_decryptor.webui.tabs.playopts import PlayOptionsTab
    t = types.SimpleNamespace(_battle_cfg=lambda: (str(tmp_path), battle(("tour.fighters.0.0.size", 60))))
    draw = lambda screen, v: PlayOptionsTab.battle_preview(t, 0, 0, 0, 0, screen, v)                    # noqa: E731
    got = {(x, v): draw(x, v) for x in ("fight", "select") for v in ("normal", "tour")}
    assert all(r.get("png", "").startswith("data:image/png") for r in got.values()), got
    assert got["fight", "normal"] != got["fight", "tour"]


# ---- the machine's own rules, compiled for the desk
@pytest.fixture(scope="module")
def desk(tmp_path_factory):
    import battle_desk as D
    try:
        return D, D.build(D.wsl_path(str(tmp_path_factory.mktemp("desk") / "desk")))
    except (OSError, RuntimeError) as e:
        pytest.skip("no C compiler: %s" % str(e)[-80:])


def test_the_machine_plays_each_version_with_its_own_values(desk):
    D, exe = desk
    sb, _port, masks = D.shot_masks()
    cfg = battle(("power_fill", 20))
    cfg["fighters"] = [side[:1] for side in cfg["fighters"]]
    for path, value in (("fighters.0.0.ability.kind", "freeze"), ("fighters.0.0.ability.value", 5),
                        ("fighters.1.0.ability.kind", "drain"), ("tour.fighters.0.0.ability.value", 2),
                        ("tour.fighters.0.0.power_own", True), ("tour.fighters.0.0.power_fill", 10)):
        cfg = sb.set_path(cfg, path, value)
    text, rival = D.cfg_of(cfg, sb, masks), cfg["fighters"][1][0]["name"]
    for is_tour, secs, fill in ((False, "5", 20.0), (True, "2", 10.0)):
        done, fills, fires = 0.0, [], set()
        for x in D.play(exe, text, 40, tour=is_tour, verbose=True)[2]:
            m = re.search(r"battle: (.+) loses ([\d.]+) \(a .* hit\)", x)
            if m and m[1] == rival:
                done += float(m[2])
            if "player 1's power is full" in x:
                fills.append(done)
                done = 0.0
            m = re.search(r"player 1 fires .+ \(freeze (\d+)\)", x)
            if m:
                fires.add(m[1])
        assert fires == {secs} and min(fills) == fill
