"""PAD-1687: every Spike 2 VPX map wires the playfield GI strings the reader used to drop.

The device table names them with no place on the title's drawing; devicexy now
keeps them (test_spike2_unplaced_lamps), and each map below puts its table's GI
bulbs on them (Jaws: test_pad1687_jaws_gi). The emulator showed each machine
switching them (off at a tilt, on with the next ball).
"""
import json
import os
import re
import shutil
import subprocess
import sys

import pytest

EMU = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "spike2_emu")
VPX = os.path.join(EMU, "vpx")
for p in (EMU, VPX):
    if p not in sys.path:
        sys.path.insert(0, p)

OD = r"C:\Users\david\OneDrive\Desktop\virtual pinball tables\originals"

#: map -> (the machine's GI LEDs, every one a map must reach, the table's file)
GI = {
    "batman.shadow.json": ({(8, 0), (8, 1), (9, 1)}, os.path.join(OD, "Batman66_1.1.0.vpx")),
    "beatles.vpxmap.json": ({(8, 0), (8, 1), (9, 0), (9, 1)}, os.path.join(OD, "beatles", "The Beatles_007.vpx")),
    "iron_maiden_le.shadow.json": ({(8, 0), (8, 1), (9, 0), (9, 1)},
                                   r"C:\tmp\vpx_new\Iron Maiden (Original 2022) VPW 1.0.12.vpx\Iron Maiden (Original 2022) VPW 1.0.12.vpx"),
    "james_bond_le.shadow.json": ({(8, 0), (8, 1), (9, 0), (9, 1), (9, 2)}, r"C:\tmp\vpx_new\bond Vpx4.3\table+bs\bond.vpx"),
    "james_bond_pro.shadow.json": ({(8, 0), (8, 1), (9, 0), (9, 1), (9, 2)}, r"C:\tmp\vpx_new\bond Vpx4.3\table+bs\bond.vpx"),
    "john_wick_le.shadow.json": ({(8, 0), (8, 1), (8, 2), (9, 0), (9, 1), (9, 2)}, os.path.join(OD, "John_Wick_Legend.vpx")),
    "john_wick_pro.shadow.json": ({(8, 0), (8, 1), (8, 2), (9, 0), (9, 1), (9, 2)}, os.path.join(OD, "John_Wick_Legend.vpx")),
    "jurassic_park_le.shadow.json": ({(8, 0), (8, 1), (9, 0), (9, 1)}, os.path.join(OD, "Jurassic Park Pro Le.vpx")),
    "jurassic_park_pro.shadow.json": ({(8, 0), (8, 1), (9, 0), (9, 1)}, os.path.join(OD, "Jurassic Park Pro Le.vpx")),
    "metallica_spike.vpxmap.json": ({(8, 0), (8, 1), (8, 2), (9, 0), (9, 1), (9, 2)},
                                    r"C:\tmp\vpx_new\Metallica Premium Monsters (Stern 2013) VPW 2.0.2.vpx\Metallica Premium Monsters (Stern 2013) VPW 2.0.2.vpx"),
    "star_wars_pro.shadow.json": ({(8, 0), (8, 1), (8, 2), (9, 0), (9, 1), (9, 2)},
                                  os.path.join(OD, "star wars stern layout llyrric 13 Jul 25.vpx")),
    "jaws_le.shadow.json": ({(8, 0), (8, 1), (9, 0), (9, 1), (9, 2)}, None),
}

#: the table's own GI switching, quieted where the machine now drives the bulbs
QUIET = {
    "batman.shadow.json": {"GiOn", "GiOff"},
    "iron_maiden_le.shadow.json": {"GiOn", "GiOff", "GIUpdateTimer_Timer", "GILightWhite", "GILightRed"},
    "star_wars_pro.shadow.json": {"GIOn", "GIOff", "SetGILightsToBlink", "SetGILightsToOff",
                                  "FlashGILightsVidMode", "EndFlashGILightsVidMode", "FlashGILightsTemp"},
}
for f in ("james_bond_le", "james_bond_pro", "john_wick_le", "john_wick_pro",
          "jurassic_park_le", "jurassic_park_pro", "jaws_le"):
    QUIET[f + ".shadow.json"] = {"GiOn", "GiOff", "GIUpdateTimer_Timer"}


def _map(f):
    return json.load(open(os.path.join(VPX, f), encoding="utf-8"))


def _gi_lamps(m):
    return {k: v for k, v in m["lamps"].items() if k != "_" and "PAD-1687" in v.get("name", "")}


@pytest.mark.parametrize("f", sorted(GI))
def test_the_map_wires_every_gi_string_and_only_gi(f):
    m = _map(f)
    want, _ = GI[f]
    gi = _gi_lamps(m) if f != "jaws_le.shadow.json" else {
        k: v for k, v in m["lamps"].items() if k.lower().startswith("gi") and k != "_"}
    assert gi, f
    used = {tuple(x) for v in gi.values() for x in v["leds"]}
    assert used == want, (f, sorted(used))
    assert not any(v.get("rgb") for v in gi.values())     # on and off; the table keeps its colours
    # a map's first-LED keys are unique per LED list (the controller keys a group by its first LED)
    first = {}
    for sect in ("lamps", "lamp_calls"):
        for k, v in m.get(sect, {}).items():
            if k != "_" and isinstance(v, dict):
                key = tuple(v["leds"][0])
                assert first.setdefault(key, v["leds"]) == v["leds"], (f, k)


@pytest.mark.parametrize("f", sorted(QUIET))
def test_the_tables_own_gi_switching_is_quieted(f):
    assert QUIET[f] <= set(_map(f)["quiet_subs"])


@pytest.mark.parametrize("f", sorted(GI))
def test_a_table_patched_before_is_told_to_patch_again(f):
    marks = [r for r in _map(f).get("repatch", []) if "PAD-1687" in r.get("since", "")]
    assert len(marks) == 1, f


def test_metallica_no_longer_forces_the_white_gi_on():
    m = _map("metallica_spike.vpxmap.json")
    assert "gi_on" not in m
    assert m["lamps"]["GI136"]["leds"] == [[9, 0], [8, 0]] and m["lamps"]["GI134"]["leds"] == [[8, 0]]
    assert not any("GI130" in x or "GI132" in x for x in m["unmapped"]["lights"])


def test_the_controller_keys_the_gi_groups():
    pc = pytest.importorskip("padcontroller")
    assert pc.VpxMap("john_wick_le").lamp_groups[1801] == [(8, 1), (9, 0), (9, 1), (9, 2)]
    assert pc.VpxMap("star_wars_pro").lamp_groups[1900] == [(9, 0), (9, 1), (9, 2)]
    assert pc.VpxMap("iron_maiden_le").lamp_groups[1901] == [(9, 1)]


@pytest.mark.skipif(not (sys.platform == "win32" and shutil.which("cscript")), reason="runs VBScript under cscript")
@pytest.mark.parametrize("f,sub,n", [("iron_maiden_le.shadow.json", "PadMaidenGi", 4), ("batman.shadow.json", "PadBatGi", 3)])
def test_the_gi_look_follows_the_machine_gi_as_a_whole(tmp_path, f, sub, n):
    """The table's GiOn/GiOff (its plastics' GI-on/off pictures) run once per change of
    the machine's GI as a whole - not per string - and the bulbs are put back after."""
    vbs = _map(f)["extra_vbs"]
    body = re.search(r"^Dim PadGiS.*?^End Sub", vbs, re.M | re.S).group(0)
    script = "\n".join([
        "Dim Log",
        "Sub GiOn_orig : Log = Log & \"on \" : End Sub",
        "Sub GiOff_orig : Log = Log & \"off \" : End Sub",
        "Sub PadReassertLamps : Log = Log & \"re \" : End Sub",
        "Sub PadMaidenBackLook : End Sub",     # PAD-1716: the back wall after GiOn/GiOff
        body,
        "%s 0, 1" % sub,                       # first word: on
        "%s 1, 1" % sub,                       # another string on: nothing
        "%s 0, 0" % sub,                       # one string off, another still on: nothing
        "\n".join("%s %d, 0" % (sub, k) for k in range(n)),   # all off: off once
        "%s %d, 1" % (sub, n - 1),             # back on
        "WScript.Echo Log"])
    (tmp_path / "t.vbs").write_text(script, encoding="latin-1")
    r = subprocess.run(["cscript", "//nologo", str(tmp_path / "t.vbs")], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0 and not r.stderr, r.stdout + r.stderr
    assert r.stdout.split() == ["on", "re", "off", "re", "on", "re"], r.stdout


@pytest.mark.parametrize("f", sorted(k for k, v in GI.items() if v[1]))
def test_the_real_table_patches_with_its_gi_on_the_machine(tmp_path, f):
    table = GI[f][1]
    if not os.path.exists(table):
        pytest.skip("the table is not on this machine")
    pv = pytest.importorskip("padvpx")
    title = f.split(".")[0]
    pv.patch(table, str(tmp_path), None, title)
    out = [n for n in os.listdir(tmp_path) if n.endswith(" (PAD).script.vbs")]
    assert len(out) == 1
    script = open(os.path.join(tmp_path, out[0]), encoding="utf-8").read()
    for q in QUIET.get(f, ()):
        assert re.search(r"^Sub %s\b[^\n]*: End Sub" % q, script, re.M | re.I), q
    gi = _gi_lamps(_map(f))
    keys = {1000 + v["leds"][0][0] * 100 + v["leds"][0][1] for v in gi.values()}
    for k in keys:
        assert re.search(r'(PadLamps\.Add "%d", Array\(|NFadeLm? %d, )' % (k, k), script), (f, k)
    names = set(re.findall(r"\b\w+\b", " ".join(re.findall(r'PadLamps\.Add "\d+", Array\(([^)]*)\)', script)))) | \
        set(re.findall(r"NFadeLm? \d+, (\w+)", script))
    assert set(gi) <= names, sorted(set(gi) - names)[:5]
    import vpxsetup
    assert vpxsetup.missed_fixes(str(tmp_path), out[0][:-len(".script.vbs")] + ".vpx",
                                 [r for r in _map(f).get("repatch", []) if "PAD-1687" in r.get("since", "")]) == []
