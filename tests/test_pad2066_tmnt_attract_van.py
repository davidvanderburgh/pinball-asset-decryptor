"""PAD-2066: on a TMNT LE table the van never caught a ball and attract kept plunging.

Measured on the rig (turtles_le 1.59): with attract's plunges kept out of the van the game
never fires VAN DOOR (none in 330 s); it opens the door only once balls reach the van. The
table took balls only while the door was open, so nothing ever went in. Now in attract
(flippers dead) every ball going up the shooter lane goes into the van; in a game only
while VAN DOOR is open.
"""
import json
import os
import pathlib
import shutil
import subprocess
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
VPX = ROOT / "tools" / "spike2_emu" / "vpx"
sys.path.insert(0, str(VPX))
MAPS = [VPX / "turtles_le.vpxmap.json", VPX / "turtles_le_glider.vpxmap.json"]


def _load(p):
    return json.loads(p.read_text(encoding="utf-8"))


@pytest.mark.parametrize("path", MAPS, ids=["le", "glider"])
def test_tables_patched_before_get_patch_again(path, tmp_path):
    ptl = pytest.importorskip("patch_turtles_le")
    vset = pytest.importorskip("vpxsetup")
    m = _load(path)
    first = m["repatch"][0]
    assert first["absent"] == ptl.ATTRACT_MARK and "van never catches a ball" in first["why"]
    # a round-4 script (door window only) is told to patch again; a new one is not
    door = "\n".join(ptl.van_door_subs(m))
    old = door.replace(ptl.ATTRACT_MARK, "")
    (tmp_path / (m["output"][:-4] + ".script.vbs")).write_text(old, encoding="utf-8")
    assert first["why"] in vset.missed_fixes(str(tmp_path), m["output"], m["repatch"])
    (tmp_path / (m["output"][:-4] + ".script.vbs")).write_text(door, encoding="utf-8")
    assert first["why"] not in vset.missed_fixes(str(tmp_path), m["output"], m["repatch"][:1])


@pytest.mark.skipif(not (sys.platform == "win32" and shutil.which("cscript")),
                    reason="runs the van VBScript under cscript")
def test_attract_balls_go_in_without_the_door_game_balls_only_with_it(tmp_path):
    ptl = pytest.importorskip("patch_turtles_le")
    vbs = "\n".join(ptl.van_door_subs(_load(MAPS[1])))
    stubs = (
        "Class Ball : Public VelY, Gone : Public Sub DestroyBall : Gone = True : End Sub : End Class\n"
        "Class Tmr : Public Pulsed : Private Sub Class_Initialize : Pulsed = 0 : End Sub : Public Sub PulseSw(n) : Pulsed = Pulsed + 1 : End Sub : End Class\n"
        "Class Flips : Public FlippersEnabled : End Class\n"
        "Dim GameTime, ActiveBall, vpmTimer, vpmFlips, padVanUp, padVanComing, padVanComeT\n"
        "Sub PadVanRollIn(n) : End Sub\n")
    run = (
        "Function Try(flips, doorAt, velY)\n"
        "\tSet ActiveBall = New Ball : ActiveBall.VelY = velY\n"
        "\tSet vpmTimer = New Tmr : Set vpmFlips = New Flips : vpmFlips.FlippersEnabled = flips\n"
        "\tpadVanUp = 0 : padVanComing = 0 : GameTime = 100000 : padVanDoorT = doorAt\n"
        "\tTry = CStr(PadVanDoorTakes) & \"/\" & CStr(ActiveBall.Gone = True) & \"/\" & CStr(vpmTimer.Pulsed)\n"
        "End Function\n"
        "WScript.Echo Try(0, -1000000, -20)\n"     # attract, no door: in
        "WScript.Echo Try(1, -1000000, -20)\n"     # game, no door: round the playfield
        "WScript.Echo Try(1, 95000, -20)\n"        # game, door open 5 s ago: in
        "WScript.Echo Try(0, -1000000, 5)\n")      # attract, ball coming down: left alone
    p = tmp_path / "van.vbs"
    p.write_bytes(("Option Explicit\n" + stubs + vbs + "\n" + run).replace("\r\n", "\n")
                  .replace("\n", "\r\n").encode("latin-1"))
    r = subprocess.run(["cscript", "//nologo", str(p)], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stdout + r.stderr
    assert r.stdout.split() == ["True/True/1", "False/False/0", "True/True/1", "False/False/0"], r.stdout


def test_rig_can_keep_attract_balls_out_of_the_van():
    # the knob the rig used to see what the game does when the van never takes a ball
    code = "import ballmodel; print(ballmodel.VAN_LOAD_ON)"
    cwd = str(ROOT / "tools" / "spike2_emu")
    out = [subprocess.run([sys.executable, "-c", code], cwd=cwd, capture_output=True, text=True,
                          env=dict(os.environ, PAD_BALL_VAN_LOAD=v), timeout=60).stdout.strip()
           for v in ("0", "1")]
    assert out == ["False", "True"]
