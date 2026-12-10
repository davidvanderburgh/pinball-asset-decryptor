"""PAD-2023: the pieces made for Msaint30's TMNT with Glider that every map
still uses: the GLIDER DIVERTER SERVO's level read from the coil drive bytes
(raw_coil_rewrite), Windows VBScript's refusals in map scripts, a list of
Action keys and the plunger key. The glider table itself is now patched from
the TMNT LE map (PAD-2027, tests/test_pad2027_tmnt_glider_remix.py)."""
import json
import pathlib
import shutil
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
VPX = ROOT / "tools" / "spike2_emu" / "vpx"
sys.path.insert(0, str(VPX))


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
