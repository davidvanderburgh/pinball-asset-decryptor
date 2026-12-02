"""PAD-1687 (Mike): JAWS 50th's GI bulbs stayed on whatever the game did with its GI.

The LE's device table names its playfield GI with no place on its drawing -
BOTTOM GI (X6) 8/0, TOP GI (X8) 8/1, BOTTOM ARCH GI (X3) 8/2, TOP GI-RED/GRN/BLU
(X8) 9/0-2 - and devicexy dropped such lamps (the PAD-517 D&D rule), so the
title's led_io.txt had no playfield GI and the map left JP's GIUpdateTimer
holding the bulbs on. On the emulator all six go dark together for each tilt
warning, off at the tilt and back with the next ball. The reader keeps them now
(test_spike2_unplaced_lamps), and the map wires JP's aGiLights to them.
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

JAWS_TABLE = r"C:\tmp\vpx_new\JAWS_50Th_Anniversary.3.2\JAWS_50Th_Anniversary.vpx"
BOTTOM = [[8, 0]]
TOP = [[8, 1], [9, 0], [9, 1], [9, 2]]


def _map():
    return json.load(open(os.path.join(VPX, "jaws_le.shadow.json"), encoding="utf-8"))


def _gi(m):
    return {k: v["leds"] for k, v in m["lamps"].items()
            if k != "_" and k.lower().startswith("gi")}


def test_the_gi_bulbs_follow_the_machine_gi_strings():
    m = _map()
    gi = _gi(m)
    assert len(gi) == 42
    assert all(v in (BOTTOM, TOP) for v in gi.values())
    assert sum(v == BOTTOM for v in gi.values()) == 19
    # the slings' bulbs are the bottom string, the top lanes' the top one
    for n in ("gi1", "gi2", "gi4", "gi5", "gi001", "gi006"):
        assert gi[n] == BOTTOM, n
    for n in ("gi15", "gi16", "gi17", "gi013", "gi014", "gi015"):
        assert gi[n] == TOP, n
    # on and off only: JP's warm bulb colour stays (the machine's RGB reads white)
    assert not any(m["lamps"][n].get("rgb") for n in gi)
    # bumperlight1 (in aGiLights too) stays the POP BUMPER insert
    assert m["lamps"]["bumperlight1"]["leds"] == [[8, 22]]


def test_jps_gi_switching_is_quieted_and_its_dof_follows_the_machine():
    m = _map()
    for sub in ("GIUpdateTimer_Timer", "GiOn", "GiOff"):
        assert sub in m["quiet_subs"]
    call = m["lamp_calls"]["PadJawsGiDof"]
    assert call["leds"] == BOTTOM and call["call"] == "PadJawsGiDof" and call["arg"] == 118
    assert "Sub PadJawsGiDof(e, v)" in m["extra_vbs"]
    # a table patched before this is told to patch again
    assert any("PAD-1687" in r.get("absent", "") and r["absent"].strip() in m["extra_vbs"]
               for r in m["repatch"])


def test_the_controller_reports_both_gi_strings():
    pc = pytest.importorskip("padcontroller")
    v = pc.VpxMap("jaws_le")
    assert v.lamp_groups[1800] == [(8, 0)]
    assert v.lamp_groups[1801] == [(8, 1), (9, 0), (9, 1), (9, 2)]
    assert 1801 not in v.rgb_groups


@pytest.mark.skipif(not os.path.exists(JAWS_TABLE), reason="JP's JAWS 50th 3.2 is not on this machine")
def test_every_bulb_of_jps_gi_collection_is_wired():
    vf = pytest.importorskip("vpxfile")
    t = vf.VpxTable(JAWS_TABLE)
    members = []
    for data in t.collections:
        name, items = "", []
        for tag, payload, _ in vf.biff_records(data, 0):
            if tag == "NAME":
                name = vf.unwide(payload).strip("\x00")
            elif tag == "ITEM":
                items.append(vf.unwide(payload).strip("\x00"))
        if name == "aGiLights":
            members = items
    assert len(members) == 43
    lamps = _map()["lamps"]
    assert [n for n in members if n not in lamps] == []


def _sub(script, name):
    mo = re.search(r"^(Sub|Function) %s\b.*?^End \1" % re.escape(name), script, re.M | re.S | re.I)
    assert mo, name
    return mo.group(0)


@pytest.mark.skipif(not (os.path.exists(JAWS_TABLE) and sys.platform == "win32" and shutil.which("cscript")),
                    reason="patches JP's JAWS 50th and runs its lamp code under cscript")
def test_the_patched_tables_gi_goes_off_and_on_with_the_machine_under_vbscript(tmp_path):
    pv = pytest.importorskip("padvpx")
    pv.patch(JAWS_TABLE, str(tmp_path), None, None)
    out = [n for n in os.listdir(tmp_path) if n.endswith(" (PAD).script.vbs")]
    assert len(out) == 1
    script = open(os.path.join(tmp_path, out[0]), encoding="utf-8").read()
    for q in ("GIUpdateTimer_Timer", "GiOn", "GiOff"):
        assert re.search(r"^Sub %s\(\) : End Sub" % q, script, re.M), q
    # Every sub PadLampsInit wires to a lamp by GetRef comes along: PAD-1716 added the back
    # wall's PadJawsBackFlash, and a fixed list here went stale (GetRef failed, PAD-1809).
    calls = sorted(set(re.findall(r'GetRef\("(\w+)"\)', _sub(script, "PadLampsInit"))))
    assert "PadJawsGiDof" in calls, calls
    code = "\n".join(_sub(script, n) for n in ["PadLampsInit", "PadUpdateLamps", "PadLampSet",
                                                "PadDim", "PadReassertLamps"] + calls)
    names = sorted(set(re.findall(r"\b[A-Za-z_]\w*\b", " ".join(
        re.findall(r"Array\(([^()]*)\)", _sub(script, "PadLampsInit"))))) - {"GetRef"})
    gi = sorted(_gi(_map()))
    test = "\n".join([
        "Dim Log, Chg",
        "Class FakeLight : Public State, Color, ColorFull, Name : End Class",
        "Class FakeController : Public Property Get ChangedLamps : ChangedLamps = Chg : End Property : End Class",
        "Dim Controller : Set Controller = New FakeController",
        "Const DOFOn = 1, DOFOff = 0",
        "Sub DOF(e, s) : Log = Log & \"dof\" & e & \"=\" & s & \" \" : End Sub",
        "\n".join("Dim %s : Set %s = New FakeLight : %s.State = 1 : %s.ColorFull = 0 : %s.Name = \"%s\""
                  % (n, n, n, n, n, n) for n in names),
        "Dim PadLamps, PadLampState, PadTick, PadDark, PadCalls",   # the bridge's globals
        code,
        "Function Lit(names) : Dim n, c : c = 0 : For Each n In names : c = c + Eval(n & \".State\") : Next : Lit = c : End Function",
        "Dim GI : GI = Array(%s)" % ", ".join('"%s"' % n for n in gi),
        "PadLampsInit",
        "Dim a(1, 1)",
        "a(0, 0) = 1800 : a(0, 1) = 0 : a(1, 0) = 1801 : a(1, 1) = 0 : Chg = a : PadUpdateLamps",
        "Log = Log & \"off\" & Lit(GI) & \" \"",
        "PadReassertLamps : Log = Log & \"still\" & Lit(GI) & \" \"",
        "a(0, 1) = 1 : a(1, 1) = 1 : Chg = a : PadUpdateLamps",
        "Log = Log & \"on\" & Lit(GI)",
        "WScript.Echo Log"])
    (tmp_path / "t.vbs").write_text(test, encoding="latin-1")
    r = subprocess.run(["cscript", "//nologo", str(tmp_path / "t.vbs")], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0 and not r.stderr, r.stdout + r.stderr
    assert r.stdout.split() == ["dof118=0", "off0", "still0", "dof118=1", "on%d" % len(gi)], r.stdout
