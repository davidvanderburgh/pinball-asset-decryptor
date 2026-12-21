"""PAD-2251: the Split Flipper Battle on every Spike 2 and Spike 3 title.

Every newest port's game has a preset; every preset is within the limits the page and the runtime keep (nothing is
cut short as it is cleaned); each player has shots on every port, from its ``shot`` lines or, with none, its
playfield switches; the shots a port's lamp lines don't tie get their inserts by name, for ``battle.cfg``'s
``insert`` lines; and Godzilla, the title the battle was made on, keeps exactly the sides it had.
"""
import glob
import json
import os
import re

import pytest

from pinball_decryptor.plugins.stern import battle_build as BB
from pinball_decryptor.plugins.stern import mode_project as MP
from pinball_decryptor.plugins.stern import split_battle as SB

PRESETS = os.path.join(os.path.dirname(SB.__file__), SB.PRESET_DIR)


def _nk(k):
    return [int(x) if x.isdigit() else x for x in re.split(r"(\d+)", k)]


def _newest():
    """{game folder: port text} for each game's newest port."""
    profs = MP.profiles()
    out = {}
    for k in sorted(profs, key=_nk):
        p = profs[k]
        path = MP.port_path(p)
        if path and os.path.isfile(path):
            out[p.game_dir] = path
    return out


NEWEST = _newest()


def _text(game):
    with open(NEWEST[game], encoding="utf-8") as f:
        return f.read()


@pytest.mark.parametrize("game,stem", [
    ("godzilla_le", "godzilla"), ("star_wars_le", "star_wars"), ("star_wars_2025_le", "star_wars"),
    ("star_wars_elg", "star_wars"), ("jurassic_park_the_pin", "jurassic_park"), ("metallica_spike", "metallica"),
    ("james_bond_60th_le", "james_bond"), ("ac_dc_remastered", "ac_dc"), ("transformers_mtmte_le", "transformers"),
    ("walking_dead_remastered_le", "walking_dead"), ("avengers_infinity_pro", "avengers_infinity"),
    ("dungeons_and_dragons_le", "dungeons_and_dragons"), ("aerosmith", "aerosmith"), ("turtles_pro", "turtles"),
])
def test_each_edition_finds_its_title_preset(game, stem):
    assert os.path.basename(SB.preset_path(game)) == stem + ".json"
    assert SB.offered(game)


def test_no_preset_no_battle():
    assert not SB.offered("no_such_title") and SB.preset("no_such_title") is None
    assert not SB.offered("")


def test_every_newest_port_has_a_preset():
    missing = sorted(g for g in NEWEST if not SB.preset_path(g))
    assert not missing, missing


@pytest.mark.parametrize("path", sorted(glob.glob(os.path.join(PRESETS, "*.json"))), ids=os.path.basename)
def test_preset_within_the_limits(path):
    with open(path, encoding="utf-8") as f:
        p = json.load(f)
    assert len(p.get("title") or "") <= SB.TITLE_MAX
    assert len(p["sides"]) == 2 and all(len(s["title"]) <= SB.TITLE_MAX for s in p["sides"])
    assert len(p["fighters"]) == 2
    for side in p["fighters"]:
        assert 3 <= len(side) <= SB.MAX_FIGHTERS
        for f in side:
            assert f["name"] and len(f["name"]) <= SB.NAME_MAX, f["name"]
            assert len(f.get("sub") or "") <= SB.SUB_MAX, f["name"]
            assert f.get("bio") and len(f["bio"]) <= SB.BIO_MAX, f["name"]
            a = f["ability"]
            assert a["kind"] in SB.ABILITIES, f["name"]
            lo, hi, _d = SB.ABILITIES[a["kind"]][2]
            assert lo <= a["value"] <= hi, (f["name"], a)
            assert a["name"] and len(a["name"]) <= SB.ABILITY_NAME_MAX, f["name"]
            assert re.match(r"#[0-9a-fA-F]{6}$", f["color"]), f["name"]
    assert 1 <= len(p["locations"]) <= SB.MAX_LOCATIONS
    assert all(len(x["name"]) <= SB.NAME_MAX for x in p["locations"])
    assert "\u2014" not in json.dumps(p, ensure_ascii=False)          # no em dashes in the shown text
    names = [f["name"].upper() for side in p["fighters"] for f in side]
    assert len(names) == len(set(names)), "a fighter on both sides"


@pytest.mark.parametrize("game", sorted(NEWEST))
def test_each_player_has_shots(game):
    t = _text(game)
    masks = BB.shot_masks(t)
    p1, p2 = SB.default_sides(t)
    assert len(p1) >= SB.MIN_SIDE_SHOTS and len(p2) >= SB.MIN_SIDE_SHOTS, (game, p1, p2)
    assert not set(p1) & set(p2)
    assert all(masks.get(n) for n in p1 + p2)
    assert not [n for n in p1 + p2 if SB._NOT_SIDES.search(n)]
    cfg = SB.defaults(game, t)
    assert cfg and [s["shots"] for s in cfg["sides"]] == [p1, p2]


@pytest.mark.parametrize("game", sorted(NEWEST))
def test_cfg_text_builds_with_inserts(game):
    t = _text(game)
    cfg = SB.defaults(game, t)
    text = SB.cfg_text(cfg, BB.shot_masks(t), inserts=SB.shot_inserts(t))
    fighters = [ln for ln in text.splitlines() if ln.startswith("fighter ")]
    want = [f["name"] for side in cfg["fighters"] for f in side]
    got = [re.sub(r"^f\d+_\d+ ", "", ln.split("|")[0].split(" ", 6)[6]) for ln in fighters]
    assert got == want   # each name in order, with its own fields
    for ln in text.splitlines():
        if ln.startswith("insert "):
            _w, mask, name = ln.split(" ", 2)
            assert int(mask, 16) and name


def test_switch_drain_groups_one_feature_into_one_shot():
    port = "\n".join([
        "switch 40 0x1 Left ramp enter", "switch 41 0x2 Left ramp made", "switch 42 0x4 (R)adroach target",
        "switch 43 0x8 R(A)droach target", "switch 44 0x10 Radroach 2 target", "switch 45 0x20 Trough 1",
        "switch 46 0x40 Shooter lane", "switch 47 0x80 Vault loop opto",
    ])
    shots = dict(SB.port_shots(port))
    assert shots["Left ramp"] == 0x2                 # its made switch alone: one shot counts once
    assert shots["Radroach target"] == 0x4 | 0x8 | 0x10
    assert shots["Vault loop"] == 0x80
    assert not [n for n in shots if "rough" in n or "hooter" in n]


def test_unnamed_shot_lines_dropped_and_split_ones_merged():
    port = "shot 0x1 Shot 0x1\nshot 0x2 Tower (0x2)\nshot 0x4 Tower (0x4)\nshot 0x8 Left ramp\n"
    assert SB.port_shots(port) == [("Tower", 0x6), ("Left ramp", 0x8)]


def test_inserts_by_name_keep_the_side():
    port = "\n".join([
        "switch 40 0x1 Right ramp made", "switch 41 0x2 Left ramp made",
        "lamp 1 0 RIGHT RAMP X  # at 0,0", "lamp 2 0 RIGHT RAMP ARROW  # at 0,0",
        "lamp 3 0 LEFT RAMP ARROW  # at 0,0", "lamp 4 0 PIP-BOY LEFT RAMP  # at 0,0",
    ])
    got = SB.shot_inserts(port)
    assert sorted(n for m, n in got if m == 0x1) == ["RIGHT RAMP ARROW", "RIGHT RAMP X"]
    assert [n for m, n in got if m == 0x2] == ["LEFT RAMP ARROW"]       # the best named, not PIP-BOY's


GODZILLA_SIDES = {}


@pytest.mark.parametrize("game", ["godzilla_le", "godzilla_pro"])
def test_godzilla_keeps_its_sides_and_needs_no_insert_lines(game):
    t = _text(game)
    p1, p2 = SB.default_sides(t)
    assert "Right ramp" in p1 and "Big loop" in p1
    assert "Left ramp" in p2 and "Building" in p2 and "Left spinner" in p2
    assert SB.shot_inserts(t) == []                  # every Godzilla shot's inserts are tied in its port
    assert SB.preset(game)["flippers"] == [5, 2]


def test_battle_mode_reads_insert_lines_and_splits_flippers_by_button():
    src = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                       "tools", "spike2_emu", "modes", "sdk")
    with open(os.path.join(src, "battle_mode.c"), encoding="utf-8") as f:
        c = f.read()
    with open(os.path.join(src, "pad_mode.h"), encoding="utf-8") as f:
        h = f.read()
    assert 's_eq(w, "insert")' in c and "pm_lamp_tie(" in c and "flips_by_button" in c
    for fn in ("int pm_lamp_tie(", "int pm_flipper_count(", "int pm_flipper_button("):
        assert fn in h


def test_refused_flipper_ability_hits_instead():
    """A title whose flippers the runtime can't hold (Transformers, AC/DC on Spike 3) refuses Freeze and Mind
    Control: the ability then hits the rival for twice its seconds in health, so its fighter isn't weaker there."""
    src = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "spike2_emu", "modes", "sdk", "battle_mode.c"), encoding="utf-8").read()
    assert "static int freeze_apply(void)" in src
    assert "if (freeze_apply()) { b.until_freeze[s] = 0; flipper_ability_refused(s, kind, value); }" in src
    assert "if (!b.until_mind[s]) flipper_ability_refused(s, kind, value);" in src
    assert "harm(!s, (int)(cfg.health * value * 2u / 100u), kind);" in src
