"""PAD-1904: John Wick VPX, the LE's car, lights, sounds and weapons crate.

Mike: "inserts and lights filled and aligned ... the car doesn't register hits
at its neutral position ... when out it is in the wrong position and the ball
goes through it ... some standups fire no sound ... confirm the weapons chest
works correctly based on Stern code."

- A retrofit trigger runs the way round the table editor draws them
  (vpxshadow.trigger_winding): the car's nose trigger, drawn the other way,
  let each ball in and out over and over.
- Out, the car stops where the machine's does (TransZ -160) and a solid unseen
  copy of it there (PadCarOut) is CAR FRONT OPTO; home, the wall and the nose
  trigger are. The car's hits play the table's crash sound.
- The spotlights and flashes are round bulb halos (copies of the flasher f2),
  not copies of an insert that lit a second insert beside the real one.
- The crate opens only while the game holds its CRATE coil; the table's own
  three-hit count is gone, and a ball in the open crate always comes out.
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

import vpxshadow  # noqa: E402

CSCRIPT = pytest.mark.skipif(not (sys.platform == "win32" and shutil.which("cscript")),
                             reason="runs the map's VBScript under cscript")
FLASHES = ["PadCarSpotlight", "PadContinentalFlashRed", "PadContinentalFlashWht",
           "PadDancefloorFlashLeft", "PadDancefloorFlashRight", "PadJobStartFlash",
           "PadLeftEjectFlash"]


def load(t):
    return json.load(open(os.path.join(VPX, t + ".shadow.json"), encoding="utf-8"))


def sub(vbs, name):
    m = re.search(r"^Sub %s\b.*?^End Sub" % re.escape(name), vbs, re.S | re.M)
    assert m, name
    return m.group(0)


def area(pts):
    n = len(pts)
    return sum(pts[i][0] * pts[(i + 1) % n][1] - pts[(i + 1) % n][0] * pts[i][1] for i in range(n))


def marks(m):
    return {r.get("absent") or r.get("old") for r in m["repatch"]}


def test_a_trigger_runs_the_editors_way_round():
    nose = [[478, 474], [557, 449], [571, 492], [492, 517]]
    assert area(nose) > 0                      # drawn the other way round
    got = vpxshadow.trigger_winding(nose)
    assert area(got) < 0 and sorted(map(tuple, got)) == sorted(map(tuple, nose))
    assert vpxshadow.trigger_winding(got) == got   # the editor's way is left alone


@pytest.mark.parametrize("t", ["john_wick_le", "john_wick_pro"])
def test_the_car_nose_counts_and_sounds(t):
    m = load(t)
    hit = m["switches"]["PadCarHit"]
    assert hit["id"] == 77 and "Fx_crash3" in hit["also"]
    assert "PadCarHit2" not in json.dumps(m)   # a second trigger covered the Continental's mouth


def test_the_le_car_is_solid_where_it_stops():
    m = load("john_wick_le")
    out = m["retrofit_items"]["PadCarOut"]
    timer = sub(m["extra_vbs"], "PadCarTimer_Timer")
    assert out["clone"] == "car" and out["fields"]["RTV5"] == -160.0
    # turned and moved aside across the Continental's mouth, as the car itself ends up
    assert out["fields"]["RTV8"] == -60.0 and out["fields"]["RTV3"] == -60.0
    assert "car.ObjRotZ = -14 + car.TransZ * 46 / 160" in timer and "car.TransX = car.TransZ * 60 / 160" in timer
    assert out["fields"]["CLDR"] == 1 and out["fields"]["TVIS"] == 0 and out["fields"]["ISTO"] == 0
    sw = m["switches"]["PadCarOut"]
    assert sw["id"] == 77 and "Fx_crash3" in sw["also"]
    assert "want = -160" in timer and "-220" not in timer
    assert "Sub PadCarOut_Hit" in marks(m)


@pytest.mark.parametrize("t", ["john_wick_le", "john_wick_pro"])
def test_every_part_of_the_car_counts(t):
    # Mike: "every part of the car should register a hit like a bash toy"
    m = load(t)
    home = m["retrofit_items"]["PadCarHome"]
    assert home["clone"] == "car" and home["at"] == [490.4, 386.6]
    assert home["fields"] == {"CLDR": 1, "TVIS": 0, "ISTO": 0, "HTEV": 1}   # where the car sits
    sw = m["switches"]["PadCarHome"]
    # Mike: "without the ability to register shots in the home position, you
    # can't advance these red car lights". The LE's game counts a hit on the
    # parked car on CAR BACK OPTO (79): on the rig a 79 hit scored 175,000 and
    # sent the car out, while 77 or 78 at home only made the game jab the car.
    assert sw["id"] == (79 if t == "john_wick_le" else 77) and "Fx_crash3" in sw["also"]
    assert sw["name"].startswith("CAR BACK OPTO" if t == "john_wick_le" else "CAR HIT OPTO")
    face = m["switches"]["Target11"]
    assert face["id"] == (79 if t == "john_wick_le" else 77)
    # out, the LE's car counts on CAR FRONT OPTO (77: 425,000 and Helipad Showdown lit)
    if t == "john_wick_le":
        assert m["switches"]["PadCarOut"]["id"] == m["switches"]["PadCarHit"]["id"] == 77
    assert "Sub PadCarHome_Hit" in marks(m)
    if t == "john_wick_le":   # it gives way to the out copy while the car is out
        assert "PadCarHome.Collidable = Not outside" in sub(m["extra_vbs"], "PadCarTimer_Timer")
        assert "Target11.Collidable = Not outside" in sub(m["extra_vbs"], "PadCarTimer_Timer")


@pytest.mark.parametrize("t", ["john_wick_le", "john_wick_pro"])
def test_the_flashes_are_round_bulb_halos(t):
    lights = load(t)["retrofit_lights"]["lights"]
    names = FLASHES + (["PadLowerLeftSpotlight"] if t == "john_wick_le" else [])
    for n in names:
        v = lights[n]
        assert v["clone"] == "f2" and v.get("round") is True, n
        assert v["fields"]["RADI"] == 45.0, n


def test_the_crate_face_is_crate_on_both():
    for t in ("john_wick_le", "john_wick_pro"):
        m = load(t)
        assert m["switches"]["Topencoffre"]["id"] == 63
        assert "Targetgun.IsDropped = 1" in m["extra_vbs"]
    le, pro = load("john_wick_le"), load("john_wick_pro")
    assert le["solenoids"]["9"]["callback"] == "PadCrate"
    assert "Sub PadCrate(e)" in marks(le)
    assert "' PAD-1904: the crate stays shut" in marks(pro)
    assert "Sub PadCrate" not in pro["extra_vbs"]          # the Pro has no crate coil
    assert "' PAD-1904: the car's nose counts each ball once" in marks(pro)


@CSCRIPT
def test_the_crate_opens_and_shuts_with_its_coil(tmp_path):
    body = """Class Prim : Public RotY, ObjRotY : End Class
Class Wall : Public Collidable : End Class
Class Tgt : Public IsDropped : End Class
Class Kick : Public Enabled : End Class
Dim coffre, coffre1, Rampcoffre, Topencoffre, Kexitcoffre
Set coffre = New Prim : Set coffre1 = New Prim : Set Rampcoffre = New Wall : Set Topencoffre = New Tgt
Set Kexitcoffre = New Kick
Sub Show : WScript.Echo coffre.RotY & "/" & coffre1.ObjRotY & "/" & Rampcoffre.Collidable & "/" & Topencoffre.IsDropped & "/" & CInt(Kexitcoffre.Enabled) : End Sub
""" + sub(load("john_wick_le")["extra_vbs"], "PadCrate") + """
PadCrate True : Show
PadCrate False : Show
"""
    vbs = tmp_path / "t.vbs"
    vbs.write_text(body, encoding="latin-1")
    r = subprocess.run(["cscript", "//nologo", str(vbs)], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stdout + r.stderr
    # open: the lid up, the crate's wall gone, its face down, its kicker off
    # (PAD-1937: the ball rolls over it into the VUK); shut: all back
    assert r.stdout.split() == ["90/180/0/1/0", "0/0/1/0/1"]
