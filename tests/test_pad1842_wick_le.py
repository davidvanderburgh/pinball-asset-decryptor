"""PAD-1842: John Wick VPX on the LE code.

Mike: "Is it possible to run the LE code with John Wick? ... Can the car swing
out as well? ... the ball lock mech needed patched because it didn't release
balls correctly ... carry over the same improvements we've already made with
the pro version? There is also a light not lined up with the insert."

- The Visual Pinball tab's John Wick row picks Pro or LE (padlaunch.model_for,
  padvpx.choose); Patch builds that machine's table.
- The LE's car follows the machine's car motor (CAR MOTOR AWAY 83 / HOME 84).
- The lock post stays down a second after the game's last LOCK POST pulse, so
  the third locked ball no longer stays behind it.
- Both maps light the dance floor inserts from the right lamps (Lclub5 is
  DANCE FLOOR 4, Lclub6 DANCE FLOOR LARGE).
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

CSCRIPT = pytest.mark.skipif(not (sys.platform == "win32" and shutil.which("cscript")),
                             reason="runs the map's VBScript under cscript")
OUT = "John_Wick_Legend (PAD).vpx"


def load(t):
    return json.load(open(os.path.join(VPX, t + ".shadow.json"), encoding="utf-8"))


def sub(vbs, name):
    m = re.search(r"^Sub %s\b.*?^End Sub" % re.escape(name), vbs, re.S | re.M)
    assert m, name
    return m.group(0)


@pytest.fixture
def kit(tmp_path, monkeypatch):
    pl = pytest.importorskip("padlaunch")
    monkeypatch.setattr(pl, "KIT", str(tmp_path / "kit.json"))
    monkeypatch.setattr(pl, "card_for", lambda t, platform="spike2": None)
    return pl


@pytest.fixture
def wick(monkeypatch):
    pv = pytest.importorskip("padvpx")

    class Fake:
        def script(self):
            return "'                 JOHN WICK Script JPSalas & marty\n"
    monkeypatch.setattr(pv.vpxfile, "VpxTable", lambda p: Fake())
    return pv


def test_the_row_picks_the_le_and_patch_takes_it(kit, wick):
    assert wick.recognise("x.vpx")[0] == "john_wick_pro", "no pick: the Pro, as before"
    kit.remember_model(OUT, "john_wick_le")
    assert kit.model_for(OUT) == "john_wick_le"
    assert wick.recognise("x.vpx")[0] == "john_wick_le"
    # a title asked for still wins, and so does the card given
    assert wick.recognise("x.vpx", title="john_wick_pro")[0] == "john_wick_pro"
    kit.remember_model(OUT, "john_wick_pro")
    assert wick.recognise("x.vpx")[0] == "john_wick_pro"


def test_the_pick_is_checked_against_the_tables_maps(kit, wick):
    vs = pytest.importorskip("vpxsetup")
    assert "error" in vs.set_model(OUT, "godzilla_pro")
    assert kit.model_for(OUT) is None
    assert vs.set_model(OUT, "john_wick_le") == {"output": OUT, "title": "john_wick_le"}
    row = [r for r in vs.known_tables("") if r["output"] == OUT][0]
    assert row["title"] == "john_wick_le" and row["models"] == {"john_wick_pro": "Pro", "john_wick_le": "LE"}
    assert wick.main(["model", OUT, "nope"]) == 1
    assert wick.main(["model", OUT, "john_wick_pro"]) == 0
    assert kit.model_for(OUT) == "john_wick_pro"


def test_the_tab_has_the_picker():
    js = open(os.path.join(os.path.dirname(EMU), "..", "pinball_decryptor", "webui", "static", "js",
                           "tabs", "vpx.js"), encoding="utf-8").read()
    assert 'call("vpx.set_model", t.output, v)' in js
    py = open(os.path.join(os.path.dirname(EMU), "..", "pinball_decryptor", "webui", "tabs", "vpx.py"),
              encoding="utf-8").read()
    assert '"vpxsetup.py", ["model"' in py


@pytest.mark.parametrize("t", ["john_wick_pro", "john_wick_le"])
def test_the_dance_floor_inserts_light_from_their_own_lamps(t):
    m = load(t)
    assert m["lamps"]["Lclub5"]["leds"] == [[9, 14]], "DANCE FLOOR 4"
    assert m["lamps"]["Lclub6"]["leds"] == [[9, 15]], "DANCE FLOOR LARGE"
    assert "Lclub5" not in m.get("dark", [])
    assert "PadDanceFloorLarge" not in json.dumps(m.get("retrofit_timers", {}))


def test_the_le_car_and_lock_are_marked_for_a_patch_again():
    m = load("john_wick_le")
    assert m["retrofit_timers"]["PadCarTimer"]["clone"] == "PulseTimer"
    marks = {r.get("absent") or r.get("old") for r in m["repatch"]}
    assert "Sub PadCarTimer_Timer" in marks
    assert "Sub PadLockPost(e) : lockarche.IsDropped = CBool(e) : PadHeldKarche_Sol e : End Sub" in marks
    assert "lockarche.IsDropped = CBool(e)" not in m["extra_vbs"]


def _cscript(tmp_path, body):
    vbs = tmp_path / "t.vbs"
    vbs.write_text(body.replace("\r\n", "\n"), encoding="latin-1")
    r = subprocess.run(["cscript", "//nologo", str(vbs)], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stdout + r.stderr
    return r.stdout.split()


@CSCRIPT
def test_the_le_car_rides_the_motor_switches(tmp_path):
    vbs = load("john_wick_le")["extra_vbs"]
    head = """Class FakeCtl
	Public sw
	Private Sub Class_Initialize : Set sw = CreateObject("Scripting.Dictionary") : End Sub
	Public Property Get Switch(n) : Switch = sw.Exists(n) And sw(n) : End Property
End Class
Class FakeCar : Public TransZ, TransX, ObjRotZ : End Class
Class FakeItem : Public Collidable, Enabled : End Class
Dim Controller, car : Set Controller = New FakeCtl : Set car = New FakeCar : car.TransZ = 0
Dim PadCarOut, PadCarHome, Ramp034, PadCarHit, Target11
Set PadCarOut = New FakeItem : Set PadCarHome = New FakeItem : Set Ramp034 = New FakeItem : Set PadCarHit = New FakeItem
Set Target11 = New FakeItem
PadCarOut.Collidable = False : PadCarHome.Collidable = True : Ramp034.Collidable = True : PadCarHit.Enabled = True
Target11.Collidable = True
Dim PadCarFrom : PadCarFrom = ""
Dim Punches : Punches = 0
Sub PadCarPunch : Punches = Punches + 1 : End Sub
Sub Ticks(n) : Dim i : For i = 1 To n : PadCarTimer_Timer : Next : WScript.Echo car.TransZ & "/" & car.ObjRotZ & "/" & car.TransX & "/" & PadCarHome.Collidable & PadCarOut.Collidable : End Sub
"""
    tail = """Ticks 5
Controller.sw(1084) = True : Ticks 5
Controller.sw(1084) = False : Ticks 10
Ticks 30
Controller.sw(1083) = True : Ticks 3
Controller.sw(1083) = False : Ticks 10
Controller.sw(1084) = True : Ticks 30
"""
    got = _cscript(tmp_path, head + sub(vbs, "PadCarTimer_Timer") + "\n" + tail
                   + "WScript.Echo Punches & Target11.Collidable\n")
    # PAD-1904: leaving home once, the car punches once; the standup on its
    # face goes with the car and is back when it is home
    assert got.pop() == "1True"
    # no switch seen: stays; home: 0; leaving home glides out to where the
    # machine's car stops (-160, PAD-1904); away then leaving it glides back;
    # home again: 0
    # out it also turns (ObjRotZ -14 to -60) and moves aside (TransX to -60),
    # across the Continental's mouth (Mike's photo, PAD-1904)
    # the whole car is solid where it is: the home copy home, the out copy out
    assert got == ["0///TrueFalse", "0/-14/0/TrueFalse", "-80/-37/-30/TrueFalse", "-160/-60/-60/FalseTrue",
                   "-160/-60/-60/FalseTrue", "-80/-37/-30/FalseTrue", "0/-14/0/TrueFalse"]


@CSCRIPT
def test_the_lock_post_stays_down_a_second_after_the_last_pulse(tmp_path):
    vbs = load("john_wick_le")["extra_vbs"]
    up = re.search(r"^Sub PadLockPostUp\b.*?^End Sub", vbs, re.S | re.M).group(0)
    head = """Class FakeWall : Public IsDropped : End Class
Class FakeTimers
	Public last
	Public Sub AddTimer(ms, what) : last = ms & ":" & what : End Sub
End Class
Dim lockarche, vpmTimer, PadLockDown
Set lockarche = New FakeWall : lockarche.IsDropped = 0
Set vpmTimer = New FakeTimers : vpmTimer.last = ""
"""
    tail = """PadLockPost True : WScript.Echo CInt(lockarche.IsDropped)
PadLockPost False : WScript.Echo CInt(lockarche.IsDropped) : WScript.Echo Replace(vpmTimer.last, " ", "_")
PadLockPost True : PadLockPostUp : WScript.Echo CInt(lockarche.IsDropped)
PadLockPost False : PadLockPostUp : WScript.Echo CInt(lockarche.IsDropped)
"""
    got = _cscript(tmp_path, head + sub(vbs, "PadLockPost") + "\n" + up + "\n" + tail)
    # down with the pulse; still down when it ends, up a second later; a
    # second that ends while the next pulse holds it leaves it down
    assert got == ["1", "1", "1000:PadLockPostUp_'", "1", "0"]


@CSCRIPT
def test_the_arch_hole_hands_the_locked_ball_on_down_the_lane(tmp_path):
    # PAD-1945: the same ball goes on, past the hole, rolling down the arch
    vbs = load("john_wick_le")["extra_vbs"]
    head = """Class FakeBall : Public X, Y, Z, VelX, VelY, VelZ : End Class
Class FakeKicker
	Public kicked
	Public Sub Kick(a, p) : kicked = a & "," & p : End Sub
End Class
Dim Karche, ActiveBall, played
Set Karche = New FakeKicker : Set ActiveBall = New FakeBall
ActiveBall.X = 436 : ActiveBall.Y = 20 : ActiveBall.Z = 91
Sub PlaySoundAt(s, o) : played = s : End Sub
"""
    tail = """Karche_Hit
WScript.Echo Karche.kicked
WScript.Echo ActiveBall.X & "," & ActiveBall.Y & "," & ActiveBall.Z & "," & ActiveBall.VelX & "," & ActiveBall.VelY
WScript.Echo played
"""
    got = _cscript(tmp_path, head + sub(vbs, "Karche_Hit") + "\n" + tail)
    assert got == ["0,0", "419,-6,94,-12,-10", "fx_metalrollingcourt"]


@CSCRIPT
def test_the_le_car_pushes_a_ball_at_its_nose_back(tmp_path):
    # PAD-1904, Mike: "it's also a kicker and should push the ball back". The
    # game jabs the car out and straight back when the ball is at its nose
    # (CAR FRONT OPTO at home, seen on the rig); leaving home, the car knocks
    # a ball there down the table, and leaves a ball anywhere else alone.
    vbs = load("john_wick_le")["extra_vbs"]
    head = """Class FakeBall : Public X, Y, Z, VelX, VelY : End Class
Function MkBall(x, y, z) : Dim o : Set o = New FakeBall : o.X = x : o.Y = y : o.Z = z : o.VelX = 0 : o.VelY = 0 : Set MkBall = o : End Function
Dim Balls : Balls = Array(MkBall(524, 513, 25), MkBall(300, 900, 25), MkBall(524, 513, 140), MkBall(524, 470, 25))
Function GetBalls : GetBalls = Balls : End Function
"""
    tail = """PadCarPunch
Dim b : For Each b In Balls : WScript.Echo b.VelX & "/" & b.VelY : Next
"""
    nl = chr(10)
    got = _cscript(tmp_path, head + sub(vbs, "PadCarPunch") + nl + re.search(r"^Function PadAtCarNose[(].*?^End Function", vbs, re.S | re.M).group(0) + nl + tail)
    # at the nose: pushed down the table (and a little right, the way the car
    # comes out); across the table, up on a ramp, or inside the car: untouched
    assert got == ["6/16", "0/0", "0/0", "0/0"]
