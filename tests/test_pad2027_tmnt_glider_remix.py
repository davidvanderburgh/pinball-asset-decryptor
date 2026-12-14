"""PAD-2027: Msaint30's new "Teenage Mutant Ninja Turtles with Glider" is
PAD's own TMNT REMIX Pro patch with his glider (GL_ ramps, GL_Diverter,
GL_SetDiverter) built in. The title is now the TMNT LE map with the glider
wired to the LE's code: Patch again makes the LE patch of Bigus's download
and keeps his table's changes on top (vpxmerge), and the LE's GLIDER
DIVERTER SERVO (9/0, read as lamp 990: 150 left, 190 centre, 230 right)
steers his glider while a ball on its deck closes GLIDER LOCK OPTO 91.
Proven in headless VPX on the merged table: ramp and deck balls close 91,
wait while the servo is centred, and leave by the side it points to."""
import json
import pathlib
import shutil
import subprocess
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
VPX = ROOT / "tools" / "spike2_emu" / "vpx"
sys.path.insert(0, str(VPX))
GLIDER = VPX / "turtles_le_glider.vpxmap.json"
LE = VPX / "turtles_le.vpxmap.json"
# the keys the glider map adds to (or sets over) the LE map
OWN = {"_", "title", "output", "table", "retrofit_timers", "repatch", "builds_on",
       "raw_coil_rewrite", "glider", "listed", "game", "retrofit_triggers"}


def _load(p):
    return json.loads(p.read_text(encoding="utf-8"))


def ptl_feed_mark():
    return pytest.importorskip("patch_turtles_le").FEED_MARK


def test_the_glider_map_is_the_le_map_plus_the_glider():
    g, le = _load(GLIDER), _load(LE)
    assert g["title"] == "turtles_le_glider" and g["game"] == "turtles_le" == le["title"]
    for k in set(g) | set(le):
        if k not in OWN:
            assert g.get(k) == le.get(k), k
    assert "listed" not in g                          # the LE map is unlisted, this one is not
    assert g["raw_coil_rewrite"]["990"] == [9, 0]
    assert g["glider"]["servo"] == 990 and g["glider"]["opto"] == 91
    assert g["retrofit_timers"] == le["retrofit_timers"]
    # PAD-2094: RAMP RIGHT EXIT sits on the right ramp's run across the top; on his
    # table that run is his GL_RampR001, so only its place differs
    gt, lt = g["retrofit_triggers"], le["retrofit_triggers"]
    assert set(gt) == set(lt) and all(gt[k] == lt[k] for k in gt if k != "PadRightRampExit")
    assert (gt["PadRightRampExit"]["surface"], lt["PadRightRampExit"]["surface"]) == ("GL_RampR001", "Ramp012")
    assert {k: v for k, v in gt["PadRightRampExit"].items() if k not in ("surface", "at")} == \
        {k: v for k, v in lt["PadRightRampExit"].items() if k not in ("surface", "at")}
    assert g["retrofit_timers"]["PadGliderTimer"]["interval_ms"] == 20
    # PAD-2027 rounds 2 and 4: both tables need Patch again for the VAN DOOR and the
    # van feeding the glider
    ptl = pytest.importorskip("patch_turtles_le")
    # PAD-2066: and for attract balls going into the van without waiting for the door
    # PAD-2075: first, for the glider keeping the van's attract ball for good
    assert g["repatch"][:5] == le["repatch"][:5]
    assert [k["absent"] for k in g["repatch"][:5]] == [ptl.VAN_ENTER_MARK, ptl.KEEP_MARK, ptl.ATTRACT_MARK, ptl.DOOR_MARK, ptl_feed_mark()]
    # PAD-2066 (reopened): the glider's own marks follow, then the LE's
    assert g["repatch"][8:] == le["repatch"][5:]
    assert [k["absent"] for k in g["repatch"][5:8]] == [ptl.GLIDER_MARK, ptl.ONE_BALL_MARK, ptl.HIDDEN_MARK]
    assert g["van_door"] == le["van_door"] and g["solenoids"]["5"]["callback"] == "PadVanDoor"
    # PAD-2102: his table sits in someone's personal Google Drive: PAD links no copy of it
    assert "url" not in g["builds_on"] and not g["table"].get("url")
    # Msaint30: his table is the LE with Glider, and must not take the name of
    # the older glider table (PAD-2023's, made on the Pro)
    assert g["output"] == "Teenage Mutant Ninja Turtles LE with Glider (PAD).vpx"
    assert g["table"]["name"] == "Teenage Mutant Ninja Turtles LE with Glider"


def test_the_glider_map_is_listed_and_loads_raw_coil_rewrite():
    padvpx = pytest.importorskip("padvpx")
    pc = pytest.importorskip("padcontroller")
    info = padvpx.maps()["turtles_le_glider"]
    assert info["listed"] and info["game"] == "turtles_le"
    assert info["detect"] == padvpx.maps()["turtles_le"]["detect"]
    vm = pc.VpxMap(None)
    vm.load(str(GLIDER))
    assert vm.raw_coil_rewrite[990] == (9, 0)
    assert not (VPX / "turtles_le_glider.shadow.json").exists()


def _glider_vbs():
    ptl = pytest.importorskip("patch_turtles_le")
    return "\n".join(ptl.glider_subs(_load(GLIDER)["glider"])), ptl


def test_the_glider_code_follows_the_servo_and_reports_the_opto():
    vbs, ptl = _glider_vbs()
    assert ptl.GLIDER_MARK in vbs and _load(GLIDER)["repatch"][5]["absent"] == ptl.GLIDER_MARK
    assert "lvl = LampState(990)" in vbs
    # the rig: 190 centred (attract), 213 at game start; the sides are 150 and 230
    assert "If lvl > 0 And lvl <= 158 Then" in vbs and "ElseIf lvl >= 222 Then" in vbs
    assert "Controller.Switch(1091) = on91" in vbs
    # his own GL_Timer caught and steered the ball by itself: the machine does now
    assert "GL_Timer.Enabled = False" in vbs and "GL_SetDiverter dir" in vbs
    # his newer GL_SetDiverter has only left and right: a centred servo centres it here
    assert "GL_Diverter.StartAngle = 4 : GL_Diverter.EndAngle = 4" in vbs
    assert "GL_primGlider.RotY = 4 : GL_primGlider2.RotY = 4" in vbs
    assert "If padGliderOn = 1 Then PadGliderSteer 0" in vbs
    # a held ball stays held while the servo is centred, wherever it settled
    assert "padGliderHeld.Exists(k)" in vbs
    # held for as long as the game keeps the servo centred; 3 s only with no servo level
    assert "If padGliderLvl > 0 Or GameTime - padGliderT0 < 3000 Then" in vbs
    # a ball the van just fed it is held wherever it lands on the deck
    assert "Or GameTime - padGliderFeedT < 3000)" in vbs
    # a table without his glider: the timer switches itself off
    assert "If padGliderOn = 0 Then PadGliderTimer.Enabled = False" in vbs


@pytest.mark.skipif(not (sys.platform == "win32" and shutil.which("cscript")),
                    reason="compiles the glider VBScript under cscript")
def test_the_glider_code_compiles_under_windows_vbscript(tmp_path):
    vbs, _ = _glider_vbs()
    p = tmp_path / "glider.vbs"
    # quit before anything runs: only the compile is checked
    p.write_bytes(("Option Explicit\r\nWScript.Quit 0\r\nDim LampState(3000), PadGliderTimer, GL_Timer, GL_Diverter, GL_primGlider, GL_primGlider2\r\n"
                   "Function GetBalls : GetBalls = Array() : End Function\r\n"
                   "Sub GL_SetDiverter(d) : End Sub\r\nDim Controller, GameTime\r\n"
                   + vbs.replace("\r\n", "\n").replace("\n", "\r\n") + "\r\n").encode("latin-1"))
    r = subprocess.run(["cscript", "//nologo", str(p)], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0 and "error" not in (r.stdout + r.stderr).lower(), r.stdout + r.stderr


def test_the_van_feeds_the_glider_so_the_game_takes_a_start():
    # PAD-2027: in attract the LE game sends balls through the van until one rests
    # on the glider (91 closed), which ends the cycle; it takes Start only while all
    # its balls are home. The van's LOWER LOCK kicked every ball onto the playfield,
    # so the cycle never ended and Start rarely took.
    ptl = pytest.importorskip("patch_turtles_le")
    g = _load(GLIDER)
    feed = "\n".join(ptl.glider_feed_subs(g["glider"]))
    assert ptl.FEED_MARK in feed
    # PAD-2066: the van's ball waits out of sight as the glider's kept ball (91 closed),
    # not on the deck. PAD-2075: and stays there for good (padGliderVan), so turning the
    # glider never lets it out; only a kept game ball drops from his portal (Kicker2)
    assert "padGliderKept = True" in feed and "padGliderVan = True" in feed and ".CreateBall" not in feed
    assert ptl.KEEP_MARK in feed
    assert "Kicker2.CreateBall : Kicker2.Kick 190, 7" in "\n".join(ptl.glider_subs(g["glider"]))
    assert "PadGliderWants = Not padGlider91 And Not padGliderKept" in feed
    van = "\n".join(ptl.pad_subs(g))
    assert "If padLowAt > 0 And PadGliderWants Then" in van and "\t\t\tPadLowTake\n\t\t\tPadGliderFeed" in van


def test_the_plain_le_has_a_glider_out_of_sight():
    ptl = pytest.importorskip("patch_turtles_le")
    le = _load(LE)
    assert [k["absent"] for k in le["repatch"][:5]] == [ptl.VAN_ENTER_MARK, ptl.KEEP_MARK, ptl.ATTRACT_MARK, ptl.DOOR_MARK, ptl.FEED_MARK]
    assert le["raw_coil_rewrite"]["990"] == [9, 0] and "deck" not in le["glider"]
    feed = "\n".join(ptl.glider_feed_subs(le["glider"]))
    assert "Controller.Switch(1091) = 1" in feed and "Controller.Switch(1091) = 0" not in feed
    # PAD-2075: the ball stays out of sight for good; turning the servo never lets it out
    assert ptl.KEEP_MARK in feed and ".CreateBall" not in feed and "LampState" not in feed
    assert "PadGliderWants" in "\n".join(ptl.pad_subs(le))


@pytest.mark.skipif(not (sys.platform == "win32" and shutil.which("cscript")),
                    reason="compiles the feed VBScript under cscript")
@pytest.mark.parametrize("which", ["glider", "le"])
def test_the_feed_code_compiles_under_windows_vbscript(tmp_path, which):
    ptl = pytest.importorskip("patch_turtles_le")
    m = _load(GLIDER if which == "glider" else LE)
    vbs = "\n".join(ptl.glider_feed_subs(m["glider"]))
    if which == "glider":
        vbs = "\n".join(ptl.glider_subs(m["glider"])) + "\n" + vbs
    p = tmp_path / "feed.vbs"
    p.write_bytes(("Option Explicit\r\nWScript.Quit 0\r\nDim LampState(3000), PadGliderTimer, GL_Timer, GL_Diverter, GL_primGlider, GL_primGlider2\r\n"
                   "Dim Kicker2, sw41\r\nFunction GetBalls : GetBalls = Array() : End Function\r\n"
                   "Sub GL_SetDiverter(d) : End Sub\r\nDim Controller, GameTime\r\n"
                   + vbs.replace("\r\n", "\n").replace("\n", "\r\n") + "\r\n").encode("latin-1"))
    r = subprocess.run(["cscript", "//nologo", str(p)], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0 and "error" not in (r.stdout + r.stderr).lower(), r.stdout + r.stderr


def test_a_pad_table_shared_as_a_file_is_known_by_its_script(monkeypatch, tmp_path):
    padvpx = pytest.importorskip("padvpx")
    fits = [(t, padvpx.maps()[t]) for t in ("turtles_pro", "turtles_le", "turtles_le_glider")]
    words = " ".join(padvpx.maps()["turtles_pro"]["detect"])
    assert padvpx.script_title('Const cGameName = "turtles_pro"\n') == "turtles_pro"
    assert padvpx.script_title('\tController.GameName = "turtles_le"\n') == "turtles_le"
    assert padvpx.script_title("no title here") == ""
    texts = {"mike": 'Const cGameName = "turtles_pro"\n' + words,
             "other": 'Const cGameName = "jaws_le"\n' + words,
             "bare": 'Const cGameName = "turtles_pro"\n'}
    monkeypatch.setattr(padvpx, "_table_script", lambda p: texts[p])
    assert padvpx.patch_of_this("mike", fits)
    assert not padvpx.patch_of_this("other", fits)
    assert not padvpx.patch_of_this("bare", fits)


def test_the_glider_title_waits_for_the_authors_table(monkeypatch, tmp_path, capsys):
    """Without Msaint30's table in the folder the patch would be the plain LE
    patch under the glider's name: Patch says where to get his table."""
    padvpx = pytest.importorskip("padvpx")
    info = padvpx.maps()["turtles_le_glider"]
    src = tmp_path / "TMNT.vpx"
    src.write_bytes(b"")
    monkeypatch.setattr(padvpx, "fitting", lambda p: [("turtles_le_glider", info)])
    monkeypatch.setattr(padvpx, "subprocess", None)       # nothing may run
    assert padvpx.patch(str(src), title="turtles_le_glider") == 2
    out = capsys.readouterr().out
    assert "Teenage Mutant Ninja Turtles LE with Glider (PAD).vpx" in out and "(from its author)" in out
    assert "drive.google" not in out          # PAD-2102


def test_a_shared_pad_table_is_read_for_its_patch_again_marks(tmp_path):
    vset = pytest.importorskip("vpxsetup")
    g = _load(GLIDER)
    (tmp_path / (g["output"][:-4] + ".script.vbs")).write_text("' an older patch\n", encoding="utf-8")
    assert g["repatch"][0]["why"] in vset.missed_fixes(str(tmp_path), g["output"], g["repatch"])
    # no script beside it and no readable table: nothing to say
    assert vset.patched_script(str(tmp_path), "Missing (PAD).vpx") == ""


def test_a_rows_patch_makes_that_rows_table_not_the_pro(monkeypatch, tmp_path, capsys):
    """Msaint30, v1.772.1: Patch again on the LE with Glider row ran on Bigus's
    download, which the Pro, LE and glider maps all fit, and wrote over his
    Pro table. The row's title (--prefer) now wins when its map fits; a
    title that does not fit the chosen file leaves the kit's own pick."""
    padvpx = pytest.importorskip("padvpx")
    fits = [(t, padvpx.maps()[t]) for t in ("turtles_pro", "turtles_le", "turtles_le_glider")]
    src = tmp_path / "Teenage Mutant Ninja Turtles (Stern-Data East mash-up) v2.86d.vpx"
    src.write_bytes(b"")
    monkeypatch.setattr(padvpx, "fitting", lambda p: fits)
    monkeypatch.setattr(padvpx.padlaunch, "model_for", lambda out: None)
    made = []

    class Stop(Exception):
        pass

    def cmd(info, table, work):
        made.append(info["output"])
        raise Stop
    monkeypatch.setattr(padvpx, "patch_cmd", cmd)
    # the glider row, with no glider table in the folder yet: the glider's
    # own message, never the Pro patch
    assert padvpx.patch(str(src), str(tmp_path), prefer="turtles_le_glider") == 2
    assert made == [] and "LE with Glider (PAD).vpx" in capsys.readouterr().out
    for prefer, out in (("turtles_le", padvpx.maps()["turtles_le"]["output"]),
                        ("jaws_le", padvpx.maps()["turtles_pro"]["output"]),
                        (None, padvpx.maps()["turtles_pro"]["output"])):
        made.clear()
        with pytest.raises(Stop):
            padvpx.patch(str(src), str(tmp_path), prefer=prefer)
        assert made == [out], prefer
    (tmp_path / "Teenage Mutant Ninja Turtles LE with Glider (PAD).vpx").write_bytes(b"")
    monkeypatch.setattr(padvpx, "patch_of_this", lambda out, fits: True)
    made.clear()
    with pytest.raises(Stop):
        padvpx.patch(str(src), str(tmp_path), prefer="turtles_le_glider")
    assert made == ["Teenage Mutant Ninja Turtles LE with Glider (PAD).vpx"]


def test_van_door_lets_attract_balls_into_the_van():
    # PAD-2027 round 4, measured on the rig (turtles_le 1.59): in attract the game
    # fires VAN DOOR, then the auto plunger, and each plunged ball goes into the van.
    # On the table they ran round the orbit, so the van never fed the glider.
    ptl = pytest.importorskip("patch_turtles_le")
    m = _load(LE)
    door = "\n".join(ptl.van_door_subs(m))
    assert ptl.DOOR_MARK in door and "Sub PadVanDoor(Enabled)" in door
    # PAD-2066: the door window holds in a game only; in attract every ball going up goes in
    assert "If GameTime - padVanDoorT > 3000 Or Not padVanDoorGame Then\n\t\tIf PadGameOn Then Exit Function" in door
    # PAD-2094: a VAN DOOR pulse in a game takes one ball, not every ball for the window
    assert "\tIf PadGameOn Then padVanDoorT = -1000000" in door
    # PAD-2075: a door opened in attract takes no game ball
    assert "padVanDoorGame = PadGameOn" in door
    assert ptl.ATTRACT_MARK in door and "PadGameOn = CBool(vpmFlips.FlippersEnabled)" in door
    assert "If ActiveBall.VelY >= 0 Then Exit Function" in door          # going up only
    assert "If padVanUp + padVanComing >= 3 Then Exit Function" in door  # a full van: round it goes
    # moving the ball inside the Hit did not hold in VPX: it is taken off and counted in
    assert "ActiveBall.DestroyBall" in door and "vpmTimer.PulseSw 1084" in door
    assert "PadVanRollIn padVanUp + padVanComing" in door
    trig = "\n".join(ptl.trigger_subs(m))
    assert "Sub PadUpperShooter_Hit\n\tIf PadVanDoorTakes Then Exit Sub" in trig
    assert ptl.van_door_subs({}) == []                                   # the Pro: no door


@pytest.mark.skipif(not (sys.platform == "win32" and shutil.which("cscript")),
                    reason="compiles the VAN DOOR VBScript under cscript")
def test_the_van_door_code_compiles_under_windows_vbscript(tmp_path):
    ptl = pytest.importorskip("patch_turtles_le")
    vbs = "\n".join(ptl.van_door_subs(_load(LE)))
    p = tmp_path / "door.vbs"
    p.write_bytes(("Option Explicit\r\nWScript.Quit 0\r\nDim GameTime, ActiveBall, vpmTimer, vpmFlips, padVanUp, padVanComing, padVanComeT\r\n"
                   "Sub PadVanRollIn(n) : End Sub\r\n"
                   + vbs.replace("\r\n", "\n").replace("\n", "\r\n") + "\r\n").encode("latin-1"))
    r = subprocess.run(["cscript", "//nologo", str(p)], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0 and "error" not in (r.stdout + r.stderr).lower(), r.stdout + r.stderr
