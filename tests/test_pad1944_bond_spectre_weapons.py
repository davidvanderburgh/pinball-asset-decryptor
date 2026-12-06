"""PAD-1944: James Bond's Spectre weapons are held off while a mode of ours blocks, as under the game's own
mini-wizards (the Bond LE owner: "I could qualify a spectre weapon during this mode. Starting a weapon is locked
out, but when you qualify you get the roving inserts cycling all around the 6 weapons which should be prevented
too").

The S-P-E-C-T-R-E targets' last letter sets FG_SPECTRE_GADGETS_MODE_READY. The game's own process then roves the
selection round the six gadget inserts, their lamp code flashes it and the selected one's shot starts that gadget,
each only while ONE check says yes (LE 1.06 0x19ec5c, Pro 1.06 0x19d46c: its multiballs, its mini-wizards, its film
modes...). The ports name that check as a gate rule (PAD-1026's `site block_rule_<n>` + `value block_rule_gate_<n>
1`) that the runtime refuses with 0 while a mode of ours blocks, unless the mode keeps it counting."""
import re
from pathlib import Path

import pytest

from pinball_decryptor.plugins.stern import game_mode_blocks as G
from tests.test_pad1026_bond_countdowns import _elf

SDK = Path(__file__).resolve().parent.parent / "tools" / "spike2_emu" / "modes" / "sdk"
#: (the "ready and nothing in the way" function, the check it asks), read off each program 2026-12-06
SPECTRE = {"james_bond_le-1.06": (0x0019ed88, 0x0019ec5c), "james_bond_pro-1.06": (0x0019d598, 0x0019d46c)}


def _rule3(key):
    text = (SDK / "ports" / (key + ".port")).read_text(encoding="utf-8")
    site = re.search(r"^site block_rule_3\s+(0x[0-9a-f]+) (0x[0-9a-f]+) (0x[0-9a-f]+)", text, re.M)
    gate = re.search(r"^value block_rule_gate_3\s+1\b", text, re.M)
    name = re.search(r"^text block_rule_name_3\s+(.+?)\s*$", text, re.M)
    return site, gate, name


@pytest.mark.parametrize("key", sorted(SPECTRE))
def test_each_bond_port_names_the_spectre_weapons_check_as_rule_3(key):
    """Appended after PAD-1026's three, so a saved mode's keep ticks (by number on the card) keep their meaning."""
    site, gate, name = _rule3(key)
    assert site and int(site.group(1), 16) == SPECTRE[key][1]
    assert gate and name and name.group(1) == "Spectre Weapons"
    w0, w1 = int(site.group(2), 16), int(site.group(3), 16)
    assert w0 == 0xE92D4038 and w1 >> 24 == 0xEB                 # push {r3, r4, r5, lr}; bl: hook_veto_bl's
    assert G.movable((w0, w1))


def test_the_60th_anniversary_names_no_spectre_check():
    site, gate, _name = _rule3("james_bond_60th_le-1.11")
    assert not site and not gate


@pytest.mark.parametrize("key", sorted(SPECTRE))
def test_the_spectre_check_is_read_from_the_program(key):
    gates = G.read_gate_rules(_elf(key))
    sp = gates[-1]
    assert (sp.gadget, sp.name, sp.rule, sp.gate) == (None, "Spectre Weapons") + SPECTRE[key]
    assert len(gates) == 4
    lines = [ln for ln in G.gate_rule_lines(gates) if not ln.startswith("#")]
    assert lines[-3].startswith("site block_rule_3 ") and "Spectre weapons' rove" in lines[-3]


def test_the_60th_anniversary_program_has_none():
    from pinball_decryptor.plugins.stern import stock_scan as S
    assert G.read_spectre_gate(S.Program(_elf("james_bond_60th_le-1.11"))) is None


def test_the_app_lists_it_as_a_feature_a_mode_may_keep_counting():
    from pinball_decryptor.plugins.stern import mode_project as MP
    profiles = MP.profiles()
    for key in ("james_bond_le_1_06", "james_bond_pro_1_06"):
        assert [n for _i, n in profiles[key].game_rules] == \
            ["Attache Case Countdown", "DB5 Countdown", "Powerpack Countdown", "Spectre Weapons"]
