"""PAD-2745: Practice mode on Stern Spike 1 plays the game's own modes, and on the plain-C Spike 2 games too."""
import os
import re

import pytest

from pinball_decryptor.core import machine_page, practice, staged_modes
from pinball_decryptor.plugins import title_store as TS
from pinball_decryptor.webui import write_scan

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OWN = {"GOT_LE-1_37": 15, "ghostbusters_le-1_17": 17, "KISS_LE-1_41_0": 15, "WWE_LE-1_35": 6}
NONE = ("WN-1_55", "can_crusher-1_01_0", "primus-1_03_0")
PORTS = os.path.join(ROOT, "tools", "spike2_emu", "modes", "sdk", "ports")


def _read(*path):
    with open(os.path.join(ROOT, *path), encoding="utf-8") as f:
        return f.read()


@pytest.fixture(scope="module")
def SM():
    return TS.store("s1m")


@pytest.fixture(scope="module")
def PM():
    import importlib.util
    spec = importlib.util.spec_from_file_location("s1_practice_modes", os.path.join(ROOT, "tools", "padvm", "s1", "practice_modes.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.parametrize("label", sorted(OWN))
def test_the_games_own_modes_go_alone(SM, PM, label):
    port = SM.load_port(label)
    names = [m["name"] for m in port["practice"]]
    assert len(names) == OWN[label] == len(set(n.upper() for n in names))
    assert TS.checker().play_alone({"practice": "on"}, port) == ["practice"]
    assert TS.checker().play_alone({"practice": "off"}, port) == []
    text = PM.table_c(port)
    assert "#define S1P_COUNT %d\n" % len(names) in text and all('"%s"' % n.upper() in text for n in names)
    assert TS.practice_picks("s1m", label)[:len(names)] == names


@pytest.mark.parametrize("label", NONE)
def test_a_game_with_no_modes_of_its_own_needs_a_custom_mode(SM, PM, label):
    port = SM.load_port(label)
    assert port["practice"] == [] and TS.checker().play_alone({"practice": "on"}, port) == []
    assert "#define S1P_COUNT 0\n" in PM.table_c(port)


def test_a_port_row_is_only_for_what_the_program_has(PM):
    every = PM.rows("GOT_LE", {"stark"})
    assert [r["name"] for r in every] == ["House Stark"]
    assert PM.rows("WN", {"stark"}) == [] and PM.rows("GOT_LE", set()) == []


def test_the_machine_waits_as_the_app_says():
    h = _read("tools", "padvm", "s1", "s1_practice.h")
    assert int(re.search(r"#define S1P_QUIET (\d+)", h).group(1)) == practice.END_QUIET_MS


def test_practice_alone_is_a_change_to_write(monkeypatch, tmp_path):
    from types import SimpleNamespace
    mod = staged_modes.module("spike1_modes")
    folder = str(tmp_path / "GOT")
    os.makedirs(folder)
    monkeypatch.setattr(mod, "title_dir", lambda label, seed=True: folder)
    monkeypatch.setattr(mod, "label_for_card", lambda path: "GOT_LE-1_37" if path else "")
    with open(os.path.join(folder, "title.cfg"), "w", encoding="utf-8") as f:
        f.write("practice = on\n")
    assert staged_modes.anything(mod, "GOT_LE-1_37")
    mfr = SimpleNamespace(key="stern", _era="spike1", capabilities=SimpleNamespace(spike1_modes=True))
    assert ("Play options: practice mode", "program", write_scan.PENDING_PLAY, "pending") in \
        write_scan.title_extra_rows(mfr, str(tmp_path), "x.iso")


def test_the_page_shows_the_modes_first(SM):
    MJ = TS.checker()
    rows = machine_page.page(MJ, "spike1", {"practice": "on"}, picks=TS.practice_picks("s1m", "GOT_LE-1_37"))
    rows = rows["rows"] if isinstance(rows, dict) else rows
    assert rows[0]["key"] == "practice" and rows[0]["values"][:2] == ["OFF", "HOUSE STARK"]
    assert rows[0]["hints"] == ["R:PICK A MODE", "R:NEXT MODE START:PLAY"]
    for hint in rows[0]["hints"]:
        assert '"%s"' % hint in _read("tools", "padvm", "padpage.h")


@pytest.mark.parametrize("name,count", [("james_bond_le-1.06", 28), ("james_bond_pro-1.06", 28), ("star_wars_elg-1.10", 3)])
def test_the_plain_c_spike_2_games_list_their_modes(name, count):
    from pinball_decryptor.plugins.stern import game_mode_start as GMS
    text = _read(PORTS, name + ".port")
    modes = GMS.modes(text)
    assert len(modes) == count and {m["route"] for m in modes} == {"gmode"}
    for m in modes:
        assert re.search(r"^value gmode_(?:proc|flag)_%d\s+\d+$" % m["n"], text, re.M), m      # how its end is seen
    if "gmode_proc_" in text:
        assert re.search(r"^site proc_exists\s", text, re.M)
    if "gmode_flag_" in text:
        assert re.search(r"^data game_flags\s", text, re.M)


def test_no_latest_spike_2_build_offers_practice_with_nothing_to_pick():
    """The builds with no mode PAD can start are older ones; a newer build of the same game lists some."""
    from pinball_decryptor.plugins.stern import game_mode_start as GMS
    best = {}
    for f in os.listdir(PORTS):
        m = re.match(r"(.+)-(\d+)\.(\d+)\.port$", f)
        if m:
            best[m[1]] = max(best.get(m[1], ((0, 0), "")), ((int(m[2]), int(m[3])), f))
    assert [f for _v, f in best.values() if not GMS.modes(_read(PORTS, f))] == []
