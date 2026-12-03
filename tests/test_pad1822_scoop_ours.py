"""PAD-1822: a video mode lit at the scoop takes the next ball there, before an award the game has lit at the scoop
(a battle's selection screen). The game's rules are shown the scoop shot without the scoop's bits while it is lit.
Proven on the Godzilla LE rig by scripts/proof_pad1822_rig.py; these pin the pieces."""

import re

import pytest

from tests.test_spike2_mode_display import SDK, _port

GODZILLAS = ["godzilla_le-1.16.port", "godzilla_pro-1.15.port", "godzilla_pro-1.16.port"]


@pytest.mark.parametrize("name", GODZILLAS)
def test_every_godzilla_names_the_scoops_bit_in_its_rules_shot(name):
    port = _port(name)
    assert port[("value", "scoop_shot_hi")] == [0x20]
    assert port[("value", "scoop_shot_lo")] == [0]
    assert port[("value", "block_battle_hi")] == [0x20]            # the same bit the battle rule hears the scoop by


def _body(src, head):
    i = src.index(head)
    return src[i:src.index("\n}\n", i)]


def test_both_rule_hooks_hand_the_scoop_shot_to_a_lit_mode_first():
    src = (SDK / "pad_mode_runtime.c").read_text(encoding="utf-8")
    battle = _body(src, "static void on_battle_shots(pm_reg *r)")
    rules = _body(src, "static void on_rule_shots(pm_reg *r, unsigned n)")
    # before the block checks, which return early when no mode of ours blocks (a lit mode is not running)
    assert battle.index("scoop_shot_ours(r);") < battle.index("if (!block_live()")
    assert rules.index("scoop_shot_ours(r);") < rules.index("!block_live()")


def test_the_scoop_shot_is_hidden_only_while_the_lit_mode_takes_the_ball():
    src = (SDK / "pad_mode_runtime.c").read_text(encoding="utf-8")
    ours = _body(src, "static int scoop_shot_ours(pm_reg *r)")
    assert '"scoop_shot_lo"' in ours and '"scoop_shot_hi"' in ours
    assert re.search(r"if \(!\(lo \| hi\) \|\| .*!lit_takes_scoop\(\)\) return 0;", ours)   # no values: as before
    assert "r[2] &= ~lo;" in ours and "r[3] &= ~hi;" in ours
    takes = src[src.index("static int lit_takes_scoop(void) {"):]
    takes = takes[:takes.index("}\n")]
    for want in ("lit_waits()", "!sg_owner", "!sg_waits()", "pm_balls_in_play() < 2"):
        assert want in takes, want
