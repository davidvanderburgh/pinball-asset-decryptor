"""PAD-2078: the Split Flipper Battle's settings, presets, shot sides and battle.cfg."""
import os

import pytest

from pinball_decryptor.plugins.stern import split_battle as sb

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PORTS = os.path.join(ROOT, "tools", "spike2_emu", "modes", "sdk", "ports")


def _port(name):
    with open(os.path.join(PORTS, name), encoding="utf-8") as f:
        return f.read()


def _masks(port_text):
    out = {}
    for line in port_text.splitlines():
        p = line.split(None, 2)
        if len(p) == 3 and p[0] == "shot":
            out[p[2].strip()] = int(p[1], 16)
    return out


def test_godzilla_preset_has_ten_fighters_a_side():
    p = sb.preset("godzilla_le")
    assert p and sb.offered("godzilla_pro") and not sb.offered("jaws")
    assert [len(x) for x in p["fighters"]] == [10, 10]
    for side in p["fighters"]:
        for f in side:
            assert f["ability"]["kind"] in sb.ABILITIES
            assert len(f["name"]) <= sb.NAME_MAX and len(f["ability"]["name"]) <= sb.ABILITY_NAME_MAX
            assert len(f["bio"]) <= sb.BIO_MAX
    names = [f["name"] for f in p["fighters"][1]]
    assert "MEGALON" in names and "SPACEGODZILLA" in names
    assert len(p["locations"]) >= 3


@pytest.mark.parametrize("port,only", [("godzilla_le-1.16.port", "Shield target center"),
                                       ("godzilla_pro-1.16.port", "Right spinner")])
def test_sides_follow_the_inserts(port, only):
    p1, p2 = sb.default_sides(_port(port))
    assert "Right ramp" in p1 and "Big loop" in p1 and only in p1
    assert "Left ramp" in p2 and "Building" in p2 and "Left spinner" in p2
    assert not set(p1) & set(p2)
    for n in p1 + p2:
        assert "sling" not in n.lower() and "lane" not in n.lower() or n == "Mecha exit bottom"


def test_defaults_are_the_tickets_rounds():
    d = sb.defaults("godzilla_le", _port("godzilla_le-1.16.port"))
    assert [r["seconds"] for r in d["rounds"]] == [75, 60, 30]
    assert d["rounds"][0]["lit"] == "all"
    assert (d["rounds"][1]["lit"], d["rounds"][1]["count"], d["rounds"][1]["every"]) == ("rotate", 2, 10)
    assert (d["rounds"][1]["add_balls"], d["rounds"][1]["add_at"]) == (2, 30)
    assert d["rounds"][2]["lit"] == "random" and d["rounds"][2]["double"] and d["rounds"][2]["balls"] > 1
    assert d["combo"]["count"] == 5 and d["combo"]["grow"] >= 1
    assert not d["on"] and sb.problems(d) == []


def test_clean_keeps_values_in_range():
    c = sb.clean({"fighters": [[{"name": "x" * 40, "color": "red", "ability": {"kind": "nope", "value": 999}}], []],
                  "rounds": [{"seconds": 5, "lit": "rotate", "count": 0}], "health": -3})
    f = c["fighters"][0][0]
    assert f["name"] == "X" * sb.NAME_MAX and f["color"] == "#ffffff"
    assert f["ability"]["kind"] == "blast" and f["ability"]["value"] == 50
    assert c["rounds"][0]["seconds"] == 10 and c["rounds"][0]["count"] == 1 and c["rounds"][0]["every"] == 10
    assert c["health"] == 20 and len(c["rounds"]) == 3
    assert "Player 2 has no fighters to pick from." in sb.problems(c)


def test_save_load_and_tick(tmp_path):
    proj = str(tmp_path)
    port = _port("godzilla_le-1.16.port")
    assert not sb.is_on(proj)
    d = sb.load(proj, "godzilla_le", port)
    d["fighters"][0][0]["name"] = "BIG G"
    d["rounds"][0]["seconds"] = 90
    sb.save(proj, d)
    assert not sb.is_on(proj)
    assert sb.set_on(proj, True) is False and sb.is_on(proj)
    back = sb.load(proj, "godzilla_le", port)
    assert back["on"] and back["fighters"][0][0]["name"] == "BIG G" and back["rounds"][0]["seconds"] == 90
    assert sb.load(proj, "jaws", "") is None


def test_cfg_text_lines():
    port = _port("godzilla_le-1.16.port")
    masks = _masks(port)
    d = sb.defaults("godzilla_le", port)
    d["fighters"][0][0]["bio"] = "has | a bar\nand a break"
    txt = sb.cfg_text(d, masks, buttons={"left": 60, "right": 59, "action": 34, "start": 36, "lane": 62},
                      music={"intro": "0x1234 a b 30000"})
    lines = txt.splitlines()
    assert "battle on" in lines and "button left 60" in lines and "button action 34" in lines
    assert "round 1 75 all 0 0 0 1 0 0" in lines
    assert "round 2 60 rotate 2 10 0 1 2 30" in lines
    assert "round 3 30 random 2 0 1 3 0 0" in lines
    side1 = [x for x in lines if x.startswith("side 1 ")][0]
    m = int(side1.split()[2], 16)
    assert m & masks["Right ramp"] and not m & masks["Left ramp"]
    fl = [x for x in lines if x.startswith("fighter ")]
    assert len(fl) == 20
    assert fl[0].startswith("fighter 1 ") and " f1_1 SHODAIGOJI|" in fl[0]
    assert fl[0].endswith("|has a bar and a break")
    assert "music intro 0x1234 a b 30000" in lines
    assert any(x.startswith("place place_1 TOKYO") for x in lines)


def test_cfg_text_refuses_a_shot_the_game_lacks():
    port = _port("godzilla_pro-1.16.port")
    d = sb.defaults("godzilla_le", _port("godzilla_le-1.16.port"))
    with pytest.raises(sb.BattleError, match="Shield target center"):
        sb.cfg_text(d, _masks(port))


def test_edits_by_path_and_shot_moves(tmp_path):
    port = _port("godzilla_le-1.16.port")
    d = sb.defaults("godzilla_le", port)
    d2 = sb.set_path(d, "rounds.1.every", 7)
    assert d2["rounds"][1]["every"] == 7 and d["rounds"][1]["every"] == 10
    d3 = sb.set_path(d, "fighters.0.0.ability.kind", "freeze")
    assert d3["fighters"][0][0]["ability"] == dict(d["fighters"][0][0]["ability"], kind="freeze", value=5)
    d4 = sb.set_path(d, "fighters.1.10", {"name": "eleventh"})
    assert len(d4["fighters"][1]) == 10                 # ten a side at most
    d5 = sb.set_path(d, "locations.0", None)
    assert d5["locations"][0]["name"] == d["locations"][1]["name"]
    d6 = sb.set_path(d, "locations.%d" % len(d["locations"]), {"name": "kyoto"})
    assert d6["locations"][-1]["name"] == "KYOTO"
    with pytest.raises(sb.BattleError):
        sb.set_path(d, "rounds.9.seconds", 5)
    m = sb.move_shot(d, "Building", 0)
    assert "Building" in m["sides"][0]["shots"] and "Building" not in m["sides"][1]["shots"]
    assert "Building" not in sb.move_shot(d, "Building", -1)["sides"][1]["shots"]

    src = tmp_path / "me.PNG"
    src.write_bytes(b"\x89PNG")
    proj = tmp_path / "proj"
    proj.mkdir()
    kept = sb.store_file(str(proj), str(src), "fighters_0_0_picture")
    assert kept == "battle/fighters_0_0_picture.png" and sb.asset_path(str(proj), kept)
    with pytest.raises(sb.BattleError):
        sb.store_file(str(proj), str(tmp_path / "x.exe"), "music_intro")


def test_page_state():
    st = sb.page_state("", "godzilla_pro", _port("godzilla_pro-1.16.port"))
    assert st["offered"] and not st["on"] and st["problems"] == []
    assert "Right spinner" in st["shots"] and not any("sling" in s.lower() for s in st["shots"])
    assert [m["key"] for m in st["music_slots"]] == list(sb.MUSIC_SLOTS)
    assert {a["key"] for a in st["abilities"]} == set(sb.ABILITIES)
    assert sb.page_state("", "jaws", "") == {"offered": False}
