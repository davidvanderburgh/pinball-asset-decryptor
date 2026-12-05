"""PAD-1902: ninuzzu's AC/DC Premium VPX table (SAM, acd_168h) on the Spike 3
AC/DC Remastered code: the map and the patcher (patch_acdc.py)."""
import json
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
VPX = ROOT / "tools" / "spike2_emu" / "vpx"
sys.path.insert(0, str(VPX))


def _map():
    return json.loads((VPX / "ac_dc_remastered.vpxmap.json").read_text(encoding="utf-8"))


def test_the_acdc_map_is_whole():
    pc = pytest.importorskip("padcontroller")
    m = _map()
    vm = pc.VpxMap(None)
    vm.load(str(VPX / "ac_dc_remastered.vpxmap.json"))
    assert m["platform"] == "spike3" and "acd_168h" in m["detect"]
    rw = {int(k): v for k, v in m["switch_rewrite"].items() if k != "_"}
    live = [v for v in rw.values() if v]
    assert len(live) == len(set(live)), "two SAM switches on one Remastered switch"
    # the virtual trough's four, the shooter lane, the FIRE button, the mini flipper buttons
    assert [rw[n] for n in (21, 20, 19, 18)] == [73, 72, 71, 70]
    assert rw[23] == 64 and rw[64] == 10 and rw[88] == 63 and rw[86] == 62
    assert m["switch_holds"]["always"] == [69, 68]          # TROUGH 5, 6
    assert set(m["switch_notes"]) >= {str(n) for n in rw}
    sols = {int(k): tuple(v["coil"]) for k, v in m["solenoids"].items() if k != "_"}
    assert sols[1] == (8, 1) and sols[2] == (8, 4) and sols[4] == (8, 6) and sols[5] == (8, 7)
    assert sols[48] == tuple(m["game_on"]["coils"][0]) and sols[46] == tuple(m["game_on"]["coils"][1])
    assert len(set(sols.values())) == len(sols), "one coil on two SAM numbers"
    # every kind of lamp the patched LampTimer converts
    for n in (1, 76, 81, 128, 130, 136, 177, 191):
        assert n in vm.raw_lamp_rewrite
    assert max(vm.raw_lamp_rewrite) <= 191
    assert set(m["lamp_notes"]) >= {str(n) for n in vm.raw_lamp_rewrite}


ACDC_SCRIPT = """On Error Resume Next
ExecuteGlobal GetTextFile("controller.vbs")
If Err Then MsgBox "You need the controller.vbs in order to run this table, available in the vp10 package"
On Error Goto 0
Const UseVPMModSol = True
LoadVPM "02800000", "Sam.VBS", 3.54
Const UseSolenoids = 1
Const cGameName = "acd_168h"
Sub ACDC_Init
\tvpmInit Me
    vpmNudge.TiltSwitch = -7
End Sub
Sub ACDC_Exit:Controller.Stop:End Sub
SolCallback(15)= "SolLFlipper"      'Left Flipper
SolCallback(16)= "SolRFlipper"      'Right Flipper
Sub LampTimer_Timer()
    Dim chgLamp, num, chg, ii
    chgLamp = Controller.ChangedLamps
    If Not IsEmpty(chgLamp) Then
        For ii = 0 To UBound(chgLamp)
            LampState(chgLamp(ii, 0) ) = chgLamp(ii, 1)       'keep the real state in an array
            FadingLevel(chgLamp(ii, 0) ) = chgLamp(ii, 1) + 4 'actual fading step
        Next
    End If
 UpdateLamps
End Sub
"""


def test_the_patcher_rewires_the_tables_script():
    import patch_acdc as pa
    m = _map()
    text, rep = pa.patch_script(ACDC_SCRIPT, m)
    assert 'ExecuteGlobal GetTextFile("PADSPIKE2.vbs")' in text and "controller.vbs\")" not in text
    assert 'Const cGameName = "ac_dc_remastered"' in text and 'PadB2SName = "acd_168h"' in text
    assert "swStartButton = 1013 : swTilt = 1015" in text and "swLRFlip = 1060 : swLLFlip = 1061" in text
    # PAD-1910: the backglass name is set before LoadVPM (which starts DOF and
    # the backglass by it): this table's cGameName comes after LoadVPM
    assert text.index('PadB2SName = "acd_168h"') < text.index('LoadVPM "01000000"')
    assert 'LoadVPM "01000000", "PADSPIKE2.vbs", 3.10' in text and "Sam.VBS" not in text
    assert "Const UseSolenoids = 2" in text and "Const UseVPMModSol = 0" in text
    assert "vpmNudge.TiltSwitch = swTilt" in text and "    PadSync" in text
    assert "SolCallback(sLLFlipper)" in text and "SolCallback(sLRFlipper)" in text
    assert "PadLamp chgLamp(ii, 0), chgLamp(ii, 1)" in text and "+ 4 'actual fading" not in text
    assert "Sub ACDC_Exit:Controller.Stop:PadStopB2S:End Sub" in text
    assert "Controller.Switch(1069) = 1" in text and "Controller.Switch(1068) = 1" in text
    assert "ACDC_KeyDown CInt(parts(1))" in text and "Sub Table1_Exit" not in text
    assert "SetLampMod n, v" in text
    with pytest.raises(SystemExit, match="lamp"):
        pa.patch_script(ACDC_SCRIPT.replace("LampState(chgLamp(ii, 0) ) = chgLamp(ii, 1)", "x"), m)


def test_a_new_or_edited_rom_map_reads_coverage_again(tmp_path, monkeypatch):
    # PAD-1902: the Coverage column's cache key counts the kit's *.vpxmap.json
    # maps too, so adding AC/DC's map (or editing one) reads the column again
    from pinball_decryptor.webui.tabs import vpx
    (tmp_path / "vpxauthor.py").write_text("")
    (tmp_path / "a.shadow.json").write_text("{}")
    monkeypatch.setattr(vpx, "kit_dir", lambda: str(tmp_path))
    cls = next(c for c in vars(vpx).values() if isinstance(c, type) and hasattr(c, "_coverage_key"))
    before = cls._coverage_key(["a"])
    (tmp_path / "ac_dc_remastered.vpxmap.json").write_text("{}")
    assert cls._coverage_key(["a"]) != before
    assert "ac_dc_remastered.vpxmap.json" in cls._coverage_key(["a"])
