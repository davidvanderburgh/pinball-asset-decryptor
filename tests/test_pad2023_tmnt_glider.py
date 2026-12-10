"""PAD-2023: Msaint30's "Teenage Mutant Ninja Turtles with Glider" VPX table
(an original-rules mash-up, no ROM) on the TMNT LE game, a map of its own
beside Bigus's TMNT table: turtles_le_glider.shadow.json, patched by
vpxshadow.py. The glider follows the LE's GLIDER DIVERTER SERVO 9/0, a
position (LE 1.59 on the rig: 150 left, 190 centre, 230 right)."""
import json
import pathlib
import shutil
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
VPX = ROOT / "tools" / "spike2_emu" / "vpx"
sys.path.insert(0, str(VPX))
MAP = VPX / "turtles_le_glider.shadow.json"


def _map():
    return json.loads(MAP.read_text(encoding="utf-8"))


def test_the_glider_map_is_the_le_game_and_its_own_table():
    padvpx = pytest.importorskip("padvpx")
    m = _map()
    assert m["model"] == "LE" and m["game"] == "turtles_le"
    info = padvpx.maps()["turtles_le_glider"]
    assert info["kind"] == "shadow" and info["game"] == "turtles_le" and info["listed"]
    # Bigus's table keeps its own map: neither map's words are in the other's table
    old = json.loads((VPX / "turtles_le.vpxmap.json").read_text(encoding="utf-8"))
    assert not set(w.lower() for w in old["detect"]) & set(w.lower() for w in m["detect"])
    assert "GliderSteerDir" in m["detect"]


def test_every_switch_and_coil_once():
    m = _map()
    ids = [v["id"] for k, v in m["switches"].items() if k != "_"]
    assert len(ids) == len(set(ids)) == 30
    coils = [tuple(v["coil"]) for k, v in m["solenoids"].items() if k != "_"]
    assert len(coils) == len(set(coils))
    sols = {k: v for k, v in m["solenoids"].items() if k != "_"}
    assert sols["10"]["coil"] == [9, 0] and sols["10"]["callback"] is None
    assert m["plunger"]["auto_plunger"] is True       # DR2 fires at full strength


def test_the_glider_servo_reaches_the_table_as_its_position():
    pc = pytest.importorskip("padcontroller")
    shadow = pytest.importorskip("vpxshadow")
    m = _map()
    vm = pc.VpxMap(None)
    vm.load(str(MAP))
    assert vm.raw_coil_rewrite[990] == (9, 0) and 990 not in vm.raw_lamp_rewrite
    # 9/0 is not also an on/off lamp: its level never drops to 0
    assert pc.lamp_number(9, 0) not in vm.lamp_groups
    calls = shadow.lamp_calls(m)
    assert [c["call"] for c in calls[990]] == ["PadGlider"]
    vbs = m["extra_vbs"]
    assert "Sub PadGlider(a, v)" in vbs and "SetDiverter padGliderDir" in vbs
    assert "padGliderDir = 1" in vbs and "padGliderDir = -1" in vbs and "padGliderDir = 0" in vbs


def test_gi_is_not_the_servo_or_the_up_post():
    m = _map()
    gi = [tuple(l) for v in m["lamp_calls"].values() if isinstance(v, dict) and v.get("call") == "PadGi"
          for l in v["leds"]]
    assert (9, 0) not in gi and (9, 1) not in gi and (8, 0) in gi
    old = json.loads((VPX / "turtles_le.vpxmap.json").read_text(encoding="utf-8"))
    assert [9, 0] not in old["gi_leds"]["leds"] and [9, 1] not in old["gi_leds"]["leds"]


def test_inserts_and_signs_brighter():
    m = _map()
    f = m["item_fields"]
    signs = [k for k in f if k.startswith(("Flasher_Training", "Flasher_Glider", "Light_FlasherTraining"))
             or k in ("L182", "L183")]
    assert signs and all(f[k]["BWTH"] >= 60 for k in signs)      # the table's were 8-10
    inserts = [v for k, v in f.items() if k[:1] in "Ll" and k[1:].isdigit()
               and k not in ("L160", "L162", "L182", "L183")]
    assert inserts and all(v["BWTH"] >= 150 for v in inserts)


def test_ramp_balls_reach_the_glider_and_close_its_opto():
    """The table's invisible Wall026 caught every wire-ramp ball short of the
    glider; with it gone a timer closes GLIDER LOCK OPTO 91 while a ball rides
    the glider and holds it while the servo sits centred (3 s at most)."""
    m = _map()
    assert m["item_fields"]["Wall026"] == {"CLDW": 0}
    assert m["retrofit_timers"]["PadGliderTimer"]["interval_ms"] == 20
    assert "PadTestTimer" not in m["retrofit_timers"]
    x = m["extra_vbs"]
    assert "Sub PadGliderTimer_Timer" in x and "Controller.Switch(1091) = on91" in x
    assert "GameTime - padGliderT0 < 3000" in x
    assert "If padGliderDir <> 0 Then padGliderHeld.RemoveAll" in x


def test_the_servo_level_is_read_from_the_coil_drive_bytes(tmp_path):
    """The rig puts the servo position (150/190/230) in the coil drive
    level bytes, not the LED bytes: raw_coil_rewrite reads it there and
    hands it to the table as Lamp(990) and through ChangedLamps."""
    import json, threading
    pc = pytest.importorskip("padcontroller")
    coilmap = pc.coilmap
    mapping = tmp_path / "coil.vpxmap.json"
    mapping.write_text(json.dumps({"raw_coil_rewrite": {"_": "why", "990": [9, 0]}}), encoding="utf-8")
    vm = pc.VpxMap(None)
    vm.load(str(mapping))
    assert vm.raw_coil_rewrite == {990: (9, 0)}
    b = pc.Bridge.__new__(pc.Bridge)
    b.map, b.lamp_state, b.lamp_pending, b.lock = vm, {}, set(), threading.Lock()
    data = bytearray(coilmap.PADLED_READ)
    data[20 + 9 * 96 + 0] = 0                       # the LED byte stays dark
    for level in (230, 190, 150):
        data[coilmap.LVL_OFF + 9 * coilmap.COIL_N + 0] = level
        b._poll_lamps(bytes(data))
        assert dict(b.changed_lamps() or [])[990] == level
        assert b.lamp(990) == level and type(b.lamp(990)) is int
    b._poll_lamps(bytes(data))
    assert not b.changed_lamps()


@pytest.mark.parametrize("entry", [{"1990": [9, 0]}, {"990": [9]}, {"990": [9, 16]}])
def test_raw_coil_rewrite_refuses_an_entry_it_cannot_read(tmp_path, entry):
    pc = pytest.importorskip("padcontroller")
    mapping = tmp_path / "bad.vpxmap.json"
    mapping.write_text(json.dumps({"raw_coil_rewrite": entry}), encoding="utf-8")
    with pytest.raises(ValueError):
        pc.VpxMap(None).load(str(mapping))


# Msaint30 on VPX 10.8 (Windows): "Compile error, Line 48484, Syntax error".
# Windows VBScript refuses a one-line If whose Then part is a call without
# arguments ("If e Then o.M Else o.N"), and the table never loads.
_ONE_LINE_ELSE = r"(?im)^[^'\n]*\bThen[ \t]+(?:Call[ \t]+)?[\w.]+(?:\(\))?[ \t]+Else\b"


def _maps_with_vbs():
    for f in sorted(VPX.glob("*.json")):
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except ValueError:
            continue
        v = d.get("extra_vbs") if isinstance(d, dict) else None
        if isinstance(v, list):
            v = "\n".join(v)
        if v:
            yield f.name, v


def test_no_map_has_a_one_line_if_windows_vbscript_refuses():
    import re
    bad = [(n, m.group(0).strip()) for n, v in _maps_with_vbs() for m in re.finditer(_ONE_LINE_ELSE, v)]
    assert not bad, bad


@pytest.mark.skipif(not (sys.platform == "win32" and shutil.which("cscript")),
                    reason="compiles the maps' VBScript under cscript")
def test_every_map_script_compiles_under_windows_vbscript(tmp_path):
    import subprocess
    bad = []
    for name, v in _maps_with_vbs():
        p = tmp_path / (name + ".vbs")
        # quit before anything runs: only the compile is checked
        p.write_bytes(("WScript.Quit 0\r\n" + v.replace("\r\n", "\n").replace("\n", "\r\n") + "\r\n")
                      .encode("latin-1", "replace"))
        r = subprocess.run(["cscript", "//nologo", str(p)], capture_output=True, text=True, timeout=60)
        if r.returncode or "error" in (r.stdout + r.stderr).lower():
            bad.append((name, (r.stdout + r.stderr).strip()))
    assert not bad, bad


ACTION_KEYS = ("LockBarKey", "PlungerKey", "13", "28", "46")
# v1.768.4's Table1_KeyDown skip list: the plunger key fell through to nothing
OLD_KEYDOWN = ("\tSelect Case KeyCode\n\t\tCase StartGameKey, AddCreditKey, AddCreditKey2, LockBarKey, "
               "13, 28, 46, 207, 19, 21, 64, 20, 35, 72, LeftFlipperKey, RightFlipperKey\n")


def test_every_key_the_table_reads_as_action_presses_the_machines(tmp_path):
    """The Glider table reads its Action button from the lockbar key, Enter,
    = and C, and its plunger key launches too. The map skips all of them for
    the table's own rules, so each must press the machine's Action button
    (1034): a cabinet with its Launch button on Enter had a dead button."""
    m = _map()
    assert tuple(m["cabinet"]["launch_key"]) == ACTION_KEYS
    for k in ACTION_KEYS:
        assert k in m["keys_skip_orig"]
    # a copy patched before is told to patch again; a fresh one is not
    vset = pytest.importorskip("vpxsetup")
    shadow = pytest.importorskip("vpxshadow")
    mark = [r for r in m["repatch"] if r["since"].startswith("PAD-2023")][0]
    assert mark["old"] in OLD_KEYDOWN
    tmp = pathlib.Path(tmp_path)
    script = tmp / (m["output"][:-4] + ".script.vbs")
    script.write_text(OLD_KEYDOWN, encoding="utf-8")
    assert mark["why"] in vset.missed_fixes(str(tmp), m["output"], m["repatch"])
    script.write_text(OLD_KEYDOWN.replace("LockBarKey, 13", "LockBarKey, PlungerKey, 13"), encoding="utf-8")
    assert mark["why"] not in vset.missed_fixes(str(tmp), m["output"], m["repatch"])


def test_a_list_of_launch_keys_makes_a_switch_line_each():
    shadow = pytest.importorskip("vpxshadow")
    sys.path.insert(0, str(ROOT / "tests"))
    tvb = pytest.importorskip("test_vpx_bridge")
    m = json.loads((VPX / "jaws_le.shadow.json").read_text(encoding="utf-8"))
    m = dict(m, cabinet=dict(m["cabinet"], launch_key=["LockBarKey", "13"]))
    out, _ = shadow.patch(tvb.PULL_TRIBUTE, m)
    down = tvb._last_sub(out, "Table1_KeyDown")
    up = tvb._last_sub(out, "Table1_KeyUp")
    for k in ("LockBarKey", "13"):
        assert "If KeyCode = %s Then Controller.Switch(1034) = True" % k in down
        assert "If KeyCode = %s Then Controller.Switch(1034) = False" % k in up


def test_no_map_drops_the_plunger_key():
    """A map that keeps the plunger key from the table's own rules must send
    it to the machine as the Action button, or the key does nothing."""
    for path in sorted(VPX.glob("*.shadow.json")):
        m = json.loads(path.read_text(encoding="utf-8"))
        skip = set(m.get("keys_skip_orig") or [])
        lk = m.get("cabinet", {}).get("launch_key") or []
        lk = {lk} if isinstance(lk, str) else set(lk)
        for k in ("PlungerKey", "28"):
            if k in skip:
                assert k in lk, (path.name, k)
