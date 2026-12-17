"""PAD-2153: counts-as rows and rules rewritten in C on Spike 3 (Fallout LE 0.82, Transformers LE 0.96).

The ports' stock_rules64 blocks (placed rule objects, the a64 slots, the game's own shot bits on
``gshot`` lines with their inserts), stock_remap reading them (port_rules' ``@object``, port_can on
placed rules, port_shots from gshot, stock.cfg rows written as masks), the block writer on a made-up
program reading, the Modes tab finding a Spike 3 card's port, and the runtime's a64 pieces in its
source. The wrap itself is proven on the Spike 3 rig (docs/plans/pad2153_spike3_stock_rules.md).
"""
import json
import os
import pathlib
import re

import pytest

from pinball_decryptor.plugins.stern import mode_project as MP
from pinball_decryptor.plugins.stern import stock_remap as SR
from pinball_decryptor.plugins.stern import stock_rules64 as R64

ROOT = pathlib.Path(__file__).resolve().parents[1]
SDK = ROOT / "tools" / "spike2_emu" / "modes" / "sdk"
RUNTIME = SDK / "pad_mode_runtime.c"
FALLOUT = str(SDK / "ports" / "spike3" / "fallout_le-0.82.port")
TRANSFORMERS = str(SDK / "ports" / "spike3" / "transformers_mtmte_le-0.96.port")


# ---- the shipped ports ---------------------------------------------------------------------------------
@pytest.mark.parametrize("port,n_rules,n_shots,shot,active,lit,field", [
    (FALLOUT, 32, 51, 47, 18, 29, 0x30),
    (TRANSFORMERS, 36, 40, 42, 17, 28, 0x20),
])
def test_each_spike3_port_places_its_rules_and_names_the_games_shots(port, n_rules, n_shots, shot, active, lit, field):
    objects = {}
    rules = SR.port_rules(port, objects)
    assert len(rules) == n_rules and set(objects) == {rid for rid, _l, _v in rules}
    assert all(obj > 0x1000 for obj in objects.values())
    assert SR.port_can(port)                                  # placed rules: no manager get needed
    p = MP.read_port(port)
    v = p["value"]
    assert (v["stock_slot_shot"], v["stock_slot_active"], v["stock_slot_lit"], v["stock_field"]) == (shot, active, lit, field)
    assert v["stock_shot_arg"] == 1 and v["stock_factor_arg"] == 2
    shots = SR.port_shots(port)
    assert len(shots) == n_shots and SR.port_game_shots(port)
    masks = [m for _n, m in shots]
    assert all(m & (m - 1) == 0 for m in masks) and len(set(masks)) == len(masks)
    names = [n for n, _m in shots]
    assert len(set(n.lower() for n in names)) == len(names) and not any(n.startswith("@") for n in names)


def test_fallout_names_its_modes_and_shots_by_their_inserts():
    rules = {rid: label for rid, label, _v in SR.port_rules(FALLOUT)}
    assert rules[0] == "Vault" and rules[1] == "Deathclaw Multiball 1" and rules[31] == "Radio Anything Goes"
    shots = dict(SR.port_shots(FALLOUT))
    assert shots["Pop Target Left"] == 0x100 and shots["Stimpak Left"] == 0x10
    text = pathlib.Path(FALLOUT).read_text(encoding="utf-8")
    assert re.search(r"^gshot 0x100\s+@861\s+Pop Target Left$", text, re.M)          # its insert's first light
    assert re.search(r"^lamp 861\b", text, re.M)


def test_the_ports_rule_lines_fit_the_runtimes_table():
    src = RUNTIME.read_text(encoding="utf-8")
    cap = int(re.search(r"#define N_STOCK_RULES\s+(\d+)", src).group(1))
    gcap = int(re.search(r"#define N_GSHOTS\s+(\d+)", src).group(1))
    for port in (FALLOUT, TRANSFORMERS):
        assert 0 < len(SR.port_rules(port)) <= cap
        assert 0 < len(SR.port_shots(port)) <= gcap


# ---- stock.cfg for a Spike 3 port ---------------------------------------------------------------------
def test_a_spike3_row_is_written_as_the_games_masks_with_the_names_beside(tmp_path):
    proj = tmp_path / "proj"
    SR.save(str(proj), [{"rule": 0, "from": "Pop Target Left", "to": "Stimpak Left"}])
    out = tmp_path / "stock.cfg"
    assert SR.write_file(str(proj), FALLOUT, str(out)) == 1
    text = out.read_text(encoding="utf-8")
    assert "counts_as 0 0x100 -> 0x10" in text
    assert "# Vault: Pop Target Left -> Stimpak Left" in text
    assert SR.parse(text) == [(0, "0x100", "0x10")]
    assert "Vault takes Pop Target Left as Stimpak Left" in SR.describe(SR.load(str(proj)), SR.port_rules(FALLOUT),
                                                                        SR.port_shots(FALLOUT))


def test_a_spike2_port_still_writes_names():
    le = str(SDK / "ports" / "godzilla_le-1.16.port")
    assert not SR.port_game_shots(le)
    text = SR.render([{"rule": 12, "from": "Left ramp", "to": "Left spinner"}], SR.port_rules(le), SR.port_shots(le))
    assert "counts_as 12 Left ramp -> Left spinner" in text


# ---- the block writer -----------------------------------------------------------------------------------
def test_lamp_names_reads_the_insert_and_its_first_light():
    text = ("lamp 841          0              STIMPAK LEFT  # lamp 285, I/O group 7 index 16, at 0,0\n"
            "lamp 900,901,902  0              RGB THING  # lamp 290, I/O group 7 index 17\n"
            "lamp 5            0              NO COMMENT\n")
    assert R64.lamp_names(text) == {285: ("STIMPAK LEFT", 841), 290: ("RGB THING", 900)}


def test_port_lines_write_the_slots_rules_and_shots():
    info = {"base": "cmode", "slots": {"entry": 19, "active": 18, "shot": 47, "lit": 29, "field": 0x30},
            "rules": [(0, 0x1901aa8, 0x66b9308, "Vault")],
            "shots": [(0x1, 0), (0x10, 285), (0x20, 285), (0x40, 999)]}
    lines = R64.port_lines(info, {285: ("STIMPAK LEFT", 841)})
    assert lines[0] == R64.BEGIN and lines[-1] == R64.END
    assert "value stock_slot_shot     47" in lines and "value stock_field         0x30" in lines
    assert "rule 0   0x01901aa8 @0x066b9308 Vault" in lines
    g = [x.split(None, 1)[1] for x in lines if x.startswith("gshot ")]
    assert [re.sub(r"\s+", " ", x) for x in g] == ["0x10 @841 Stimpak Left", "0x20 @841 Stimpak Left 2",
                                                   "0x1 Shot 0x1", "0x40 Shot 0x40"]


def test_apply_rewrites_its_own_block_and_nothing_else(tmp_path, monkeypatch):
    port = tmp_path / "t.port"
    port.write_text("game t\nversion 1\nlamp 841 0 STIMPAK LEFT  # lamp 285\n", encoding="utf-8", newline="\n")
    info = {"base": "cmode", "slots": {"entry": 19, "active": 18, "shot": 47, "lit": 29, "field": 0x30},
            "rules": [(0, 0x10, 0x20, "A")], "shots": [(0x10, 285)]}
    monkeypatch.setattr(R64, "read", lambda raw: info)
    R64.apply(str(port), b"")
    R64.apply(str(port), b"")                                # twice: one block
    text = port.read_text(encoding="utf-8")
    assert text.count(R64.BEGIN) == 1 and text.startswith("game t\nversion 1\nlamp 841")
    assert SR.port_shots(str(port)) == [("Stimpak Left", 0x10)]


def test_read_refuses_a_32_bit_program():
    with pytest.raises(R64.NotApplicable):
        R64.read(b"\x7fELF\x01\x01\x01" + b"\0" * 64)


# ---- the Modes tab finds a Spike 3 card's port ------------------------------------------------------------
def test_the_tab_takes_the_spike3_port_for_a_spike3_card(tmp_path):
    from pinball_decryptor.webui.modes_stock_remap import StockRemapMixin

    proj = tmp_path / "fo"
    proj.mkdir()
    name = "fallout_le-0_82_0_spike3.Release.64G.sdcard-secure.raw"
    (proj / ".extract_source.json").write_text(json.dumps({"input_path": str(proj / name), "input_name": name}),
                                               encoding="utf-8")

    class Tab(StockRemapMixin):
        def __init__(self):                                 # no window: only _remap_port is asked
            pass

        def project(self):
            return str(proj)

    port, why = Tab()._remap_port()
    assert why == "" and os.path.basename(port) == "fallout_le-0.82.port"
    assert os.path.basename(os.path.dirname(port)) == "spike3"


# ---- the runtime's a64 pieces ---------------------------------------------------------------------------
def test_the_runtime_reads_placed_rules_gshots_and_the_a64_arguments():
    src = RUNTIME.read_text(encoding="utf-8")
    assert 'str_eq(key, "gshot")' in src and "static void gshot_line(" in src
    assert "static int stock_rules_placed(void)" in src
    assert '"stock_shot_arg"' in src and '"stock_factor_arg"' in src
    poll = src[src.index("static void stock_lamps_poll(void)"):]
    poll = poll[:poll.index("\n}\n")]
    # the stand-in's inserts go through the gshot table on a port that has one
    assert "pm_lamp_shot(" not in poll and "pm_lamp_release_shot(" not in poll and "lamps[kn].shot" not in poll
    assert "stock_lamp_hold(" in poll and "stock_lamp_release(" in poll
