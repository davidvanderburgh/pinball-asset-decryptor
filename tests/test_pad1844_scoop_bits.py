"""PAD-1844: PAD-1822's scoop shot bits for every Spike 2 title whose rules hear the scoop as a shot, so a video mode
lit at the scoop takes the next ball there on them too. Each bit was read on the rig (every rule's shot handler logged
while each playfield switch was made) and no other switch sends it."""

import re

import pytest

from pinball_decryptor.plugins.stern import portgen
from tests.test_spike2_mode_display import PORTS, SDK, _port

# title prefix: (scoop_shot_lo, scoop_shot_hi, scoop_shot_also_lo)
BITS = {
    "avengers_infinity_le-": (0, 0x200, None),      # Subway VUK
    "deadpool_": (0x100, 0, None),                   # Hellhouse eject
    "dungeons_and_dragons_": (0x1, 0, None),         # left eject
    "john_wick_": (0x8, 0, None),                    # left eject
    "king_kong_": (0, 0x120000, None),               # KONG CAVE MADE + the cave's VUK (lo 0x1 is every switch's)
    "mando_": (0x2, 0, None),                        # left scoop / left eject
    "sword_of_rage_": (0x80000, 0, 0x20000000),      # castle VUK; 0x20000000 the LE's 1-bank drop sends as well
    "venom_": (0x100, 0, None),                      # SCOOP MADE OPTO
}
PORTS_1844 = sorted(p.name for p in PORTS.glob("*.port") for t in BITS if p.name.startswith(t)
                    and "site scoop_handler" in p.read_text(encoding="utf-8"))


def test_every_title_with_a_scoop_and_rule_handlers_is_covered():
    assert len(PORTS_1844) == 21
    for p in PORTS.glob("*.port"):
        text = p.read_text(encoding="utf-8")
        # James Bond's block_rule sites are gadget countdowns (`value block_rule_gate_<n>`), not shot handlers
        if (re.search(r"^site scoop_handler", text, re.M) and re.search(r"^site block_rule_\d", text, re.M)
                and "block_rule_gate_" not in text):
            assert "value scoop_shot_lo" in text, p.name


@pytest.mark.parametrize("name", PORTS_1844)
def test_each_port_names_its_scoops_own_bits(name):
    lo, hi, also = next(v for t, v in BITS.items() if name.startswith(t))
    port = _port(name)
    assert port[("value", "scoop_shot_lo")] == [lo]
    assert port[("value", "scoop_shot_hi")] == [hi]
    assert port.get(("value", "scoop_shot_also_lo")) == (None if also is None else [also])


def test_a_shared_bit_comes_off_only_a_shot_with_the_scoops_own():
    src = (SDK / "pad_mode_runtime.c").read_text(encoding="utf-8")
    i = src.index("static int scoop_shot_ours(pm_reg *r)")
    ours = src[i:src.index("\n}\n", i)]
    early = re.search(r"if \(!\(lo \| hi\) \|\| !\(r\[2\] & lo \|\| r\[3\] & hi\) .*return 0;", ours)
    assert early and early.start() < ours.index('"scoop_shot_also_lo"') < ours.index("r[2] &= ~lo")


def test_the_bits_are_the_titles_own_and_kept_whole_by_the_port_maker():
    for v in ("scoop_shot_lo", "scoop_shot_hi", "block_battle_lo", "block_battle_hi"):
        assert v in portgen.TITLE_VALUES and v in portgen.SHOT_VALUES
