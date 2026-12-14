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
    # PAD-2075: the glider keeping the van's ball comes first; the van's own fix follows
    first = m["repatch"][2]
    assert m["repatch"][0]["absent"] == ptl.VAN_ENTER_MARK    # PAD-2079
    assert m["repatch"][1]["absent"] == ptl.KEEP_MARK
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
        "Function Try(flips, doorAt, doorGame, velY)\n"
        "\tSet ActiveBall = New Ball : ActiveBall.VelY = velY\n"
        "\tSet vpmTimer = New Tmr : Set vpmFlips = New Flips : vpmFlips.FlippersEnabled = flips\n"
        "\tpadVanUp = 0 : padVanComing = 0 : GameTime = 100000 : padVanDoorT = doorAt : padVanDoorGame = doorGame\n"
        "\tTry = CStr(PadVanDoorTakes) & \"/\" & CStr(ActiveBall.Gone = True) & \"/\" & CStr(vpmTimer.Pulsed)\n"
        "End Function\n"
        "WScript.Echo Try(0, -1000000, False, -20)\n"     # attract, no door: in
        "WScript.Echo Try(1, -1000000, False, -20)\n"     # game, no door: round the playfield
        "WScript.Echo Try(1, 98000, True, -20)\n"         # game, door opened in the game 2 s ago: in (open_ms 3 s, PAD-2094)
        "WScript.Echo Try(1, 95000, False, -20)\n"        # PAD-2075: door opened in attract, then Start: round the playfield
        "WScript.Echo Try(0, -1000000, False, 5)\n")      # attract, ball coming down: left alone
    p = tmp_path / "van.vbs"
    p.write_bytes(("Option Explicit\n" + stubs + vbs + "\n" + run).replace("\r\n", "\n")
                  .replace("\n", "\r\n").encode("latin-1"))
    r = subprocess.run(["cscript", "//nologo", str(p)], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stdout + r.stderr
    assert r.stdout.split() == ["True/True/1", "False/False/0", "True/True/1", "False/False/0", "False/False/0"], r.stdout


def test_rig_can_keep_attract_balls_out_of_the_van():
    # the knob the rig used to see what the game does when the van never takes a ball
    code = "import ballmodel; print(ballmodel.VAN_LOAD_ON)"
    cwd = str(ROOT / "tools" / "spike2_emu")
    out = [subprocess.run([sys.executable, "-c", code], cwd=cwd, capture_output=True, text=True,
                          env=dict(os.environ, PAD_BALL_VAN_LOAD=v), timeout=60).stdout.strip()
           for v in ("0", "1")]
    assert out == ["False", "True"]


# ---- reopened: a ball stuck behind the one parked on the glider (Msaint30's glider table) ----
# MEASURED on the rig (turtles_le 1.59): in a game the servo stays centred (190) with the
# attract ball parked on the glider, through LEFT RAMP ENTER closes, until the first Action
# press, then each press swings it 230 / 150. His left ramp feeds the glider, so a ramp ball
# came down onto the centred glider and stopped behind the parked one.

def test_glider_tables_patched_before_one_ball_get_patch_again(tmp_path):
    ptl = pytest.importorskip("patch_turtles_le")
    vset = pytest.importorskip("vpxsetup")
    m = _load(MAPS[1])
    marks = [k["absent"] for k in m["repatch"]]
    assert marks.index(ptl.ONE_BALL_MARK) == marks.index(ptl.GLIDER_MARK) + 1
    entry = m["repatch"][marks.index(ptl.ONE_BALL_MARK)]
    assert "stops on the glider behind the ball parked there" in entry["why"]
    subs = "\n".join(ptl.glider_subs(m["glider"]))
    assert ptl.ONE_BALL_MARK in subs
    out = tmp_path / (m["output"][:-4] + ".script.vbs")
    out.write_text(subs.replace(ptl.ONE_BALL_MARK, ""), encoding="utf-8")
    assert entry["why"] in vset.missed_fixes(str(tmp_path), m["output"], m["repatch"])
    out.write_text(subs, encoding="utf-8")
    assert entry["why"] not in vset.missed_fixes(str(tmp_path), m["output"], [entry])


@pytest.mark.skipif(not (sys.platform == "win32" and shutil.which("cscript")),
                    reason="runs the glider VBScript under cscript")
def test_glider_keeps_one_ball_and_lets_the_next_one_by(tmp_path):
    ptl = pytest.importorskip("patch_turtles_le")
    g = _load(MAPS[1])["glider"]
    vbs = "\n".join(ptl.glider_subs(g))
    stubs = (
        "Class Ball : Public X, Y, Z, VelX, VelY, VelZ, ID, Gone\n"
        "\tPublic Sub DestroyBall : Gone = True : End Sub\nEnd Class\n"
        "Class Obj : Public Enabled, RotY, ObjRotZ, StartAngle, Made, KickDir\n"
        "\tPublic Sub CreateBall : Made = Made + 1 : End Sub\n"
        "\tPublic Sub Kick(a, b) : KickDir = a : End Sub\nEnd Class\n"
        "Class Ctl : Public sw : Private Sub Class_Initialize : Set sw = CreateObject(\"Scripting.Dictionary\") : End Sub\n"
        "\tPublic Property Let Switch(n, v) : sw(n) = v : End Property\n"
        "\tPublic Property Get Switch(n) : Switch = sw.Exists(n) And sw(n) : End Property\nEnd Class\n"
        "Dim GameTime, Controller, balls, LampState(1000), GL_Timer, GL_Diverter, GL_primGlider, GL_primGlider2, glSide\n"
        "Set Controller = New Ctl : Set GL_Timer = New Obj : Set GL_Diverter = New Obj\n"
        "Set GL_primGlider = New Obj : Set GL_primGlider2 = New Obj\n"
        "Dim %s : Set %s = New Obj : %s.Made = 0\n"
        "Sub GL_SetDiverter(d) : glSide = d : If d = -1 Then GL_primGlider.RotY = -50 Else GL_primGlider.RotY = 0\nEnd Sub\n"
        "Function GetBalls : GetBalls = balls : End Function\n"
        "Function NewBall(x, y, id) : Set NewBall = New Ball : NewBall.X = x : NewBall.Y = y : NewBall.Z = %d : NewBall.ID = id : NewBall.Gone = False : End Function\n"
        % ((g["feed"]["kicker"],) * 3 + (g["deck"]["z_above"] + 50,)))
    x = (g["deck"]["x"][0] + g["deck"]["x"][1]) // 2
    y_top = g["hold_above_y"] - 20
    run = (
        "Dim a, b, r : GameTime = 10000 : LampState(%(s)d) = 190\n"
        "Set a = NewBall(%(x)d, %(y)d, 1) : balls = Array(a) : PadGliderTimer_Timer\n"
        "GameTime = 10100 : PadGliderTimer_Timer\n"
        "r = \"held=\" & padGliderHeld.Count & \" 91=\" & Controller.Switch(%(o)d)\n"
        "GameTime = 10200 : Set b = NewBall(%(x)d, %(y)d - 40, 2) : balls = Array(a, b) : PadGliderTimer_Timer\n"
        "r = r & \" gone=\" & a.Gone & \" kept=\" & padGliderKept & \" side=\" & glSide & \" rot=\" & GL_primGlider.RotY & \" 91=\" & Controller.Switch(%(o)d)\n"
        "GameTime = 10300 : balls = Array() : PadGliderTimer_Timer\n"
        "r = r & \" empty91=\" & Controller.Switch(%(o)d) & \" made=\" & %(k)s.Made\n"
        "GameTime = 10400 : LampState(%(s)d) = 230 : PadGliderTimer_Timer\n"
        "r = r & \" turned=\" & glSide & \" made=\" & %(k)s.Made & \" kept=\" & padGliderKept & \" 91=\" & Controller.Switch(%(o)d)\n"
        "WScript.Echo r\n"
        % {"s": g["servo"], "x": x, "y": y_top, "o": 1000 + g["opto"], "k": g["feed"]["kicker"]})
    f = tmp_path / "t.vbs"
    f.write_text(stubs + vbs + "\n" + run, encoding="utf-8")
    out = subprocess.run(["cscript", "//nologo", str(f)], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stdout + out.stderr
    got = out.stdout.strip()
    # one ball parked: held, GLIDER LOCK OPTO closed
    assert got.startswith("held=1 91=True"), got
    # a second ball arrives: the parked one is kept off the table, 91 stays closed, the
    # glider's flipper turns to its last side (left) for the newcomer, the model stays centred
    assert ("gone=True kept=True side=1 rot=%s 91=True" % g["centre"]["model"]) in got, got
    # the deck empties: the kept ball still counts, nothing sent yet
    assert "empty91=True made=0" in got, got
    # the game turns the glider right: the kept ball comes back from the feed kicker
    assert got.endswith("turned=-1 made=1 kept=False 91=True"), got


# ---- reopened again: no ball on the glider's wire form before a game (Msaint30) ----
# The game loads one of the van's attract balls onto the glider (GLIDER LOCK OPTO 91) before it
# takes a Start. The reporter: on the machine no ball rests on the wire form, so it waits out of
# sight as the glider's kept ball and comes out when the game turns the glider to a side.

def test_glider_tables_patched_before_the_hidden_attract_ball_get_patch_again(tmp_path):
    ptl = pytest.importorskip("patch_turtles_le")
    vset = pytest.importorskip("vpxsetup")
    m = _load(MAPS[1])
    marks = [k["absent"] for k in m["repatch"]]
    assert marks.index(ptl.HIDDEN_MARK) == marks.index(ptl.ONE_BALL_MARK) + 1
    entry = m["repatch"][marks.index(ptl.HIDDEN_MARK)]
    assert "wire form before a game" in entry["why"]
    subs = "\n".join(ptl.glider_feed_subs(m["glider"]))
    assert ptl.HIDDEN_MARK in subs and ".CreateBall" not in subs
    out = tmp_path / (m["output"][:-4] + ".script.vbs")
    out.write_text(subs.replace(ptl.HIDDEN_MARK, ""), encoding="utf-8")
    assert entry["why"] in vset.missed_fixes(str(tmp_path), m["output"], m["repatch"])
    out.write_text(subs, encoding="utf-8")
    assert entry["why"] not in vset.missed_fixes(str(tmp_path), m["output"], [entry])
    # the LE map has no glider deck: its van ball was always kept out of sight
    assert ptl.HIDDEN_MARK not in "\n".join(ptl.glider_feed_subs({k: v for k, v in m["glider"].items() if k != "deck"}))


@pytest.mark.skipif(not (sys.platform == "win32" and shutil.which("cscript")),
                    reason="runs the glider VBScript under cscript")
def test_glider_attract_ball_waits_out_of_sight(tmp_path):
    ptl = pytest.importorskip("patch_turtles_le")
    g = _load(MAPS[1])["glider"]
    vbs = "\n".join(ptl.glider_subs(g) + ptl.glider_feed_subs(g))
    stubs = (
        "Class Ball : Public X, Y, Z, VelX, VelY, VelZ, ID, Gone\n"
        "\tPublic Sub DestroyBall : Gone = True : End Sub\nEnd Class\n"
        "Class Obj : Public Enabled, RotY, StartAngle, EndAngle, Made, KickDir\n"
        "\tPublic Sub CreateBall : Made = Made + 1 : End Sub\n"
        "\tPublic Sub RotateToEnd : End Sub\n"
        "\tPublic Sub Kick(a, b) : KickDir = a : End Sub\nEnd Class\n"
        "Class Ctl : Public sw : Private Sub Class_Initialize : Set sw = CreateObject(\"Scripting.Dictionary\") : End Sub\n"
        "\tPublic Property Let Switch(n, v) : sw(n) = v : End Property\n"
        "\tPublic Property Get Switch(n) : Switch = sw.Exists(n) And sw(n) : End Property\nEnd Class\n"
        "Dim GameTime, Controller, balls, LampState(1000), GL_Timer, GL_Diverter, GL_primGlider, GL_primGlider2, glSide\n"
        "Dim PadGliderTimer : Set PadGliderTimer = New Obj\n"
        "Set Controller = New Ctl : Set GL_Timer = New Obj : Set GL_Diverter = New Obj\n"
        "Set GL_primGlider = New Obj : Set GL_primGlider2 = New Obj\n"
        "Dim sw41 : Set sw41 = New Obj : sw41.Made = 0\n"
        "Dim %s : Set %s = New Obj : %s.Made = 0\n"
        "Sub GL_SetDiverter(d) : glSide = d : If d = -1 Then GL_primGlider.RotY = -50 Else GL_primGlider.RotY = 0\nEnd Sub\n"
        "Function GetBalls : GetBalls = balls : End Function\n"
        "Function NewBall(x, y, id) : Set NewBall = New Ball : NewBall.X = x : NewBall.Y = y : NewBall.Z = %d : NewBall.ID = id : NewBall.Gone = False : End Function\n"
        % ((g["feed"]["kicker"],) * 3 + (g["deck"]["z_above"] + 50,)))
    x = (g["deck"]["x"][0] + g["deck"]["x"][1]) // 2
    y_top = g["hold_above_y"] - 20
    run = (
        "Dim a, r : balls = Array() : GameTime = 10000 : LampState(%(s)d) = 190\n"
        "PadGliderTimer_Timer\n"
        "r = \"wants=\" & PadGliderWants : PadGliderFeed : PadGliderTimer_Timer\n"
        "r = r & \" made=\" & %(k)s.Made & \" 91=\" & Controller.Switch(%(o)d)\n"
        "GameTime = 10000 + %(f)d : PadGliderTimer_Timer\n"
        "r = r & \" later91=\" & Controller.Switch(%(o)d) & \" wants=\" & PadGliderWants & \" side=\" & glSide & \" rot=\" & GL_primGlider.RotY\n"
        "GameTime = GameTime + 100 : Set a = NewBall(%(x)d, %(y)d, 7) : balls = Array(a) : PadGliderTimer_Timer\n"
        "r = r & \" ramp_held=\" & padGliderHeld.Count & \" made=\" & %(k)s.Made\n"
        "GameTime = GameTime + 100 : balls = Array() : PadGliderTimer_Timer\n"
        "r = r & \" passed91=\" & Controller.Switch(%(o)d) & \" side=\" & glSide\n"
        "GameTime = GameTime + 100 : LampState(%(s)d) = 150 : PadGliderTimer_Timer\n"
        "r = r & \" turned=\" & glSide & \" made=\" & %(k)s.Made & \" kept=\" & padGliderKept & \" 91=\" & Controller.Switch(%(o)d)\n"
        "WScript.Echo r\n"
        % {"s": g["servo"], "x": x, "y": y_top, "o": 1000 + g["opto"], "k": g["feed"]["kicker"],
           "f": ptl.GLIDER_FEED_MS})
    f = tmp_path / "t.vbs"
    f.write_text(stubs + vbs + "\n" + run, encoding="utf-8")
    out = subprocess.run(["cscript", "//nologo", str(f)], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stdout + out.stderr
    got = out.stdout.strip()
    # the van's ball is wanted, but no ball is made on the wire form; 91 closes once it would have arrived
    assert got.startswith("wants=True made=0 91=0 "), got        # 0: never set
    # then it counts on GLIDER LOCK OPTO; the glider's flipper points to its last side, the model centred
    assert ("later91=True wants=False side=1 rot=%s" % g["centre"]["model"]) in got, got
    # a ramp ball reaching the centred glider is not held: it runs past, 91 stays closed for the kept ball
    assert "ramp_held=0 made=0" in got and "passed91=True side=1" in got, got
    # PAD-2075: the game turns the glider, the van's ball stays put with 91 closed. Letting it out
    # made an extra ball, and once 91 opened the game centred the glider and ignored Action (rig)
    assert got.endswith("turned=1 made=0 kept=True 91=True"), got
