"""PAD-1907: fAthAwg's AC-DC Remastered VPX table (JPSalas's LUCI table, SAM
acd_170h) on the Spike 3 AC/DC Remastered code: the generated map and the
patcher (patch_acdc_fathawg.py)."""
import json
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
VPX = ROOT / "tools" / "spike2_emu" / "vpx"
sys.path.insert(0, str(VPX))
MAP = VPX / "ac_dc_remastered_fathawg.vpxmap.json"


def _map():
    return json.loads(MAP.read_text(encoding="utf-8"))


def test_the_map_is_what_the_generator_writes():
    import gen_acdc_fathawg_map as g
    base = json.loads(pathlib.Path(g.BASE).read_text(encoding="utf-8"))
    want = json.dumps(g.build(base), indent=1, ensure_ascii=False) + "\n"
    assert MAP.read_text(encoding="utf-8") == want, "run gen_acdc_fathawg_map.py again"


def test_the_map_runs_the_acdc_card_beside_ninuzzus():
    m = _map()
    base = json.loads((VPX / "ac_dc_remastered.vpxmap.json").read_text(encoding="utf-8"))
    assert m["title"] == "ac_dc_remastered_fathawg" and m["game"] == "ac_dc_remastered"
    assert m["platform"] == "spike3" and m["patcher"] == "patch_acdc_fathawg.py"
    assert "acd_170h" in m["detect"] and "acd_168h" not in m["detect"]
    assert m["table"]["url"] == "https://vpuniverse.com/files/file/32736-acdc-remastered/"
    # the same switches and coils as ninuzzu's table
    assert m["switch_rewrite"] == base["switch_rewrite"] and m["solenoids"] == base["solenoids"]
    assert m["switch_holds"] == base["switch_holds"] and m["game_on"] == base["game_on"]
    raw = m["raw_lamp_rewrite"]
    # the lamps only this table has: ENCORE and the FIRE button's red, green, blue
    assert raw["38"] == [8, 51] and raw["59"] == [1, 5] and raw["60"] == [1, 4] and raw["61"] == [1, 7]
    assert "38" not in m["unmapped"]["lamps"]
    for k, v in base["raw_lamp_rewrite"].items():
        if k != "_":
            assert raw[k] == v
    assert set(m["lamp_notes"]) >= {k for k in raw if k != "_"}
    pc = pytest.importorskip("padcontroller")
    vm = pc.VpxMap(None)
    vm.load(str(MAP))
    assert vm.game == "ac_dc_remastered" and 61 in vm.raw_lamp_rewrite


def test_each_acdc_table_fits_its_own_map(tmp_path):
    pv = pytest.importorskip("padvpx")
    maps = pv.maps()
    assert maps["ac_dc_remastered_fathawg"]["game"] == "ac_dc_remastered"
    words = {t: [w.lower() for w in maps[t].get("detect", [])] for t in maps}
    fathawg = FATHAWG_SCRIPT.lower()
    ninuzzu = fathawg.replace("acd_170h", "acd_168h")
    fits = lambda s: [t for t, ws in words.items() if ws and all(w in s for w in ws)]
    assert fits(fathawg) == ["ac_dc_remastered_fathawg"]
    assert "ac_dc_remastered_fathawg" not in fits(ninuzzu)


FATHAWG_SCRIPT = """On Error Resume Next
ExecuteGlobal GetTextFile("controller.vbs")
If Err Then MsgBox "You need the controller.vbs in order to run this table, available in the vp10 package"
On Error Goto 0
const UseVPMModSol = True 'this is not en option
LoadVPM "03060000", "SAM.VBS", 3.26
Const cGameName = "acd_170h"
Const UseSolenoids = 1
Sub table1_Init
    vpmInit me
    vpmNudge.TiltSwitch = -7
    On Error Resume Next
    InitVpmFFlipsSAM
    If Err Then MsgBox "You need the latest sam.vbs in order to run this table"
    On Error Goto 0
End Sub
SolCallback(15) = "SolLFlipper"                                     'Left Flipper
SolCallback(16) = "SolRFlipper"                                     'Right Flipper
SolModCallBack(17) = "Flasher17"
Sub Flasher17(m):m = m / 255:f17.State = m:End Sub
Sub LampTimer_Timer()
    Dim chgLamp, num, chg, ii
    chgLamp = Controller.ChangedLamps
    If Not IsEmpty(chgLamp) Then
        For ii = 0 To UBound(chgLamp)
            LampState(chgLamp(ii, 0) ) = chgLamp(ii, 1) 'keep the real state in an array
        Next
    End If
    UpdateLamps
End Sub
"""


def test_the_patcher_rewires_the_tables_script():
    import patch_acdc_fathawg as pf
    m = _map()
    text, rep = pf.patch_script(FATHAWG_SCRIPT, m)
    assert 'ExecuteGlobal GetTextFile("PADSPIKE2.vbs")' in text and "controller.vbs\")" not in text
    assert 'Const cGameName = "ac_dc_remastered_fathawg"' in text and 'PadB2SName = "acd_170h"' in text
    assert "swStartButton = 1013 : swTilt = 1015" in text
    # PAD-1910: the backglass name is set before LoadVPM (which starts DOF and
    # the backglass by it): this table's cGameName comes after LoadVPM
    assert text.index('PadB2SName = "acd_170h"') < text.index('LoadVPM "01000000"')
    assert 'LoadVPM "01000000", "PADSPIKE2.vbs", 3.10' in text and "SAM.VBS" not in text
    assert "Const UseSolenoids = 2" in text and "Const UseVPMModSol = 0" in text
    assert "vpmNudge.TiltSwitch = swTilt" in text and "    PadSync" in text
    # sam.vbs's fast flips would MsgBox under PADSPIKE2.vbs: gone
    assert "\n    InitVpmFFlipsSAM" not in text
    assert "SolCallback(sLLFlipper)" in text and "SolCallback(sLRFlipper)" in text
    assert "PadLamp chgLamp(ii, 0), chgLamp(ii, 1)" in text
    assert "Execute SolModCallback(n - 160)" in text
    assert "Sub Table1_Exit:Controller.Stop:PadStopB2S:End Sub" in text
    assert "Controller.Switch(1069) = 1" in text and "Controller.Switch(1068) = 1" in text
    assert "Table1_KeyDown CInt(parts(1))" in text and "ACDC_KeyDown" not in text
    with pytest.raises(SystemExit, match="lamp"):
        pf.patch_script(FATHAWG_SCRIPT.replace("LampState(chgLamp(ii, 0) ) = chgLamp(ii, 1)", "x"), m)
    with pytest.raises(SystemExit, match="Table1_Exit"):
        pf.patch_script(FATHAWG_SCRIPT + "Sub Table1_Exit:Controller.Stop:End Sub\n", m)
    # ninuzzu's table is not this patcher's
    with pytest.raises(SystemExit):
        pf.patch_script(FATHAWG_SCRIPT.replace("acd_170h", "acd_168h"), m)


def test_ninuzzus_patcher_is_unchanged_by_the_shared_sync_block():
    import patch_acdc as pa
    lines = pa.sync_block(json.loads((VPX / "ac_dc_remastered.vpxmap.json").read_text(encoding="utf-8")), "ACDC")
    assert any("ACDC_KeyDown CInt(parts(1))" in s for s in lines)
    assert any("Sub PadSync" in s for s in lines)
