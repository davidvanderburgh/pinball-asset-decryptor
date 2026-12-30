"""PAD-2690: the handicap that comes with a player's saved name, on every maker's runtime (Stern's is PAD-2655's).

A level that is not 0 goes before the operator's row, 0 leaves the row, nothing is asked without the Handicap option on the
card, and the game's own ball save waits for the answer to the start of the game."""
import os
import re
import shutil
import subprocess
import sys

import pytest

from tests import test_pad2467_names_godot as GD
from tests import test_pad2467_names_unity as UN
from tests.test_pad2467_names_feed import _run as feed_run, harness  # noqa: F401
from tests.test_pad2467_names_proc import _App, _ball, _start, _wait, proc  # noqa: F401
from tests.test_pad2467_names_unity import exe  # noqa: F401
from tests.test_pad2496_jjp import host, in_order, play  # noqa: F401
from tests.test_pad2519_cgc_page import NEXT, OPEN, SAVE, CHANGE, Rig  # noqa: F401

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
needs_gcc = pytest.mark.skipif(not (shutil.which("gcc") and sys.platform.startswith("linux")), reason="needs gcc on Linux")
SAVE_LINE = "handicap_ball_save = -5 -3 -1 5 10 20\n"
ODD = [([2, 0, -1, 1], [2, 0, -1, 1]), ([9, -9], [3, -3, 0, 0]), (["2", 1.5, None, True], [0, 0, 0, 0]), ("no", [0] * 4), ({}, [0] * 4)]


def _src(*p):
    with open(os.path.join(ROOT, *p), encoding="utf-8-sig") as f:
        return f.read().replace("\r\n", "\n")


# ------------------------------------------------------------------- the C feed: Jersey Jack, Pinball Brothers, Chicago
@needs_gcc
@pytest.mark.parametrize("levels,want", ODD)
def test_the_c_feed_reads_each_level(harness, tmp_path, levels, want):  # noqa: F811
    app = _App(["Ann", "Bob", "Cy", "Di"], levels)
    out, log = feed_run(harness, tmp_path, app.srv.server_port,
                        "names 1\ntakelevels\nstart\nsleep 500\nnamed\nattract\n")
    assert [x for x in out if x.startswith("LEVELS")] == ["LEVELS %d %d %d %d waiting 0" % tuple(want)], log
    assert re.findall(r"handicap: player (\d) \((\w+)\) at ([+-]\d), with the name", log) == [
        (str(i + 1), n, "%+d" % h) for i, (n, h) in enumerate(zip(app.names, want)) if h]
    assert set(app.asked[:1]) == {"1"}


@needs_gcc
def test_the_c_feed_asks_nothing_without_the_option_and_waits_with_it(harness, tmp_path):  # noqa: F811
    app = _App(["Ann"], [2])
    out, _log = feed_run(harness, tmp_path, app.srv.server_port, "names 1\nstart\nsleep 400\nnamed\nattract\n")
    assert "LEVELS 0 0 0 0 waiting 0" in out and set(app.asked) == {None}
    app = _App(["Ann"], [2])
    app.wait = 1.0
    out, _log = feed_run(harness, tmp_path, app.srv.server_port,
                         "names 1\ntakelevels\nstart\nsleep 300\nnamed\nsleep 1500\nnamed\nattract\n")
    assert [x for x in out if x.startswith("LEVELS")] == ["LEVELS 0 0 0 0 waiting 1", "LEVELS 2 0 0 0 waiting 0"]


@needs_gcc
def test_names_dropped_take_their_levels_along(harness, tmp_path):  # noqa: F811
    app = _App(["Ann"], [2])
    script = "names 1\ntakelevels\nstart\nsleep 400\nnamed\nattract\nsleep 300\nstart\nsleep 400\nnamed\nattract\n"
    real = app.srv.RequestHandlerClass.do_POST

    def post(self):
        if sum(b.get("event") == "game_start" for _h, b in app.posts):
            app.names = []
        real(self)
    app.srv.RequestHandlerClass.do_POST = post
    out, log = feed_run(harness, tmp_path, app.srv.server_port, script)
    assert [x for x in out if x.startswith("LEVELS")][-1] == "LEVELS 0 0 0 0 waiting 0", log


# ------------------------------------------------------------------- Jersey Jack's runtime around a scripted game
ANSWER = 'answer {"rev":5,"names":["Ann","Bob"],"levels":[%s]}'


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="needs Linux gcc")
@pytest.mark.parametrize("row,levels,want", [("0 0", "2,0", "player 1's is 20 s"), ("-3 0", "2,0", "player 1's is 20 s"),
                                             ("-3 0", "0,2", "player 1's is 5 s")])
def test_jjp_the_name_goes_before_the_row(play, row, levels, want):  # noqa: F811
    log = play("handicap = %s\n%s" % (row, SAVE_LINE),
               "coop 2; asking; state 5; wait 100; saver 10; launched; wait 300; %s; wait 300" % (ANSWER % levels))
    assert log.count("ball save: ") == 1
    in_order(log, "> launched", want)
    in_order(log, "with the name", want)                    # it waited for the answer


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="needs Linux gcc")
def test_jjp_a_mode_plays_at_the_names_level(play):  # noqa: F811
    log = play("handicap = 0\n", "coop 1; asking; %s; state 5; wait 100; sw switch_ramp_enter; wait 300" % (ANSWER % "2"))
    in_order(log, "player 1 (Ann) at +2", "handicap +2")
    log = play("handicap = 1\n", "coop 1; state 5; wait 100; sw switch_ramp_enter; wait 300")
    assert "handicap +1" in log


# ------------------------------------------------------------------- Pinball Brothers
def test_pb_asks_the_name_before_the_row():
    s = _src("tools", "padvm", "pbmodes.h")
    body = s[s.index("static int pl_hc(int"):]
    body = body[:body.index("\n}")]
    assert "names_level(" in body and body.index("cp") < body.index("names_level(")       # a competition game first: 0
    assert "names_take_levels(PL.hc_on)" in _src("tools", "padvm", "pb_names.h")


# ------------------------------------------------------------------- Chicago Gaming's rules library
@needs_gcc
def test_chicago_plays_a_mode_at_the_names_level(tmp_path, monkeypatch):
    real = subprocess.run
    monkeypatch.setattr(subprocess, "run", lambda a, *k, **kw: real(a[:1] + ["-DNAMED"] + a[1:] if a[0] == "gcc" else a, *k, **kw))
    rig = Rig(tmp_path, title="handicap = -1\n")
    monkeypatch.undo()
    row, two, back = (x for x in rig("lv", "named=2", "lv", "named=0", "lv") if x.startswith("lv"))
    assert row == back == "lv 18 4 2 0" and two == "lv 24 3 2 0"


def test_chicagos_two_libraries_agree():
    """The feed is shipped built, the rules library is built at Write: the struct between them has one number."""
    assert "padrules_votes.h" in _src("tools", "cgc_emu", "build_feed.py")
    feed = _src("tools", "cgc_emu", "cgc_feed.c")
    assert "names_take_levels(v && v->levels)" in feed and "v->level[i] = (signed char)names_level(i + 1)" in feed


@pytest.mark.parametrize("handicap,named", [("handicap = 0\n", 1), ("", 0)])
def test_only_a_card_with_the_option_takes_levels(tmp_path, handicap, named):
    from tests.test_pad2519_cgc_page import _folder, _mk
    for label in ("MM", "PF"):
        try:
            d, port = _folder(tmp_path, label, handicap + "coop = on\n")
        except (KeyError, FileNotFoundError):
            continue
        out = tmp_path / ("lib_%s" % label)
        _mk(label).write_lib(d, port, str(out))
        data = (out / "include" / "padrules_data.h").read_text(encoding="utf-8")
        assert "#define PR_NAMED %d\n" % named in data, label


# ------------------------------------------------------------------- the Python games
def test_python_reads_each_level(proc):  # noqa: F811
    for levels, want in ODD:
        assert proc.Names.read_levels(levels, ["Ann", "Bob", "Cy", "Di"]) == want
    assert proc.Names.read_levels([2, 2], ["", "Bob"]) == [0, 2]


def test_python_the_name_goes_before_the_row(proc, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setitem(proc.LEVELS, "hc_on", True)
    monkeypatch.setitem(proc.LEVELS, "hc", [-3, -1, 0, 0])
    app = _App(["Ann", "Bob"], [2, 0])
    app.wait = 0.4
    fd, g, rt = _start(proc, tmp_path, app)
    rt.evt_game_starting()
    _ball(g, rt, 1)
    rt.mode_tick()
    import time
    assert proc.Names.on.waiting(time.time()) and proc.level_of(0)[0] == -3
    assert _wait(rt, lambda: proc.level_of(0)[0] == 2)
    assert not proc.Names.on.waiting(time.time())
    assert [proc.level_of(p)[0] for p in range(4)] == [2, -1, 0, 0] and proc.LEVELS["hc"] == [-3, -1, 0, 0]
    assert "1" in app.asked and any("player 1 (Ann) at +2, with the name" in x for x in proc.lines)
    monkeypatch.setitem(proc.COMP, "game", True)
    assert proc.level_of(0)[0] == 0
    monkeypatch.setitem(proc.COMP, "game", False)
    monkeypatch.setitem(proc.LEVELS, "hc_on", False)
    assert proc.level_of(0)[0] == 0 and not proc.Names.on.waiting(time.time())


def test_python_asks_nothing_without_the_option(proc, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setitem(proc.LEVELS, "hc_on", False)
    app = _App(["Ann"], [2])
    fd, g, rt = _start(proc, tmp_path, app)
    rt.evt_game_starting()
    _ball(g, rt, 1)
    assert _wait(rt, lambda: app.asked)
    assert set(app.asked) == {None} and proc.level_of(0)[0] == 0


# ------------------------------------------------------------------- Spooky's Unity games
UNITY_MAIN = """public static class Levels { public static void Main(string[] a) {
    PadLevels.HcOn = a[1] == "1";
    Feed.Make(a[0]); Feed.On.GameStart();
    System.Threading.Thread.Sleep(100);
    Console.WriteLine("FIRST " + PlayerNames.Waiting() + " " + PlayerNames.Level(0));
    for (int t = 0; t < 1500; t += 10) { Feed.On.Poll(); PlayerNames.On.Tick(); System.Threading.Thread.Sleep(10); }
    Console.WriteLine("LEVELS " + PlayerNames.Waiting() + " " + string.Join(" ", new[] { 0, 1, 2, 3, 4, -1 }.Select(p => PlayerNames.Level(p).ToString()).ToArray()));
} }
"""


@pytest.fixture(scope="module")
def unity_exe(tmp_path_factory):
    if not shutil.which("mcs") or not shutil.which("mono"):
        pytest.skip("needs Mono's compiler (mcs) and mono")
    src = open(UN.CS, encoding="utf-8-sig").read().replace("\r\n", "\n")
    feed = src[src.index("public class Feed {"):src.index("// ------------------------------------------------------------------ mode boards")]
    d = tmp_path_factory.mktemp("cs")
    (d / "t.cs").write_text(UN.STAND_IN + UNITY_MAIN + feed, encoding="utf-8")
    got = subprocess.run(["mcs", "-nologo", "-main:Levels", "-out:" + str(d / "t.exe"), str(d / "t.cs")], capture_output=True, text=True)
    assert got.returncode == 0, got.stdout + got.stderr
    return str(d / "t.exe")


@pytest.mark.parametrize("levels,want", ODD)
def test_unity_reads_each_level(unity_exe, tmp_path, levels, want):
    app = _App(["Ann", "Bob", "Cy", "Di"], levels)
    app.wait = 0.5
    out = UN._run(unity_exe, UN._cfg(tmp_path, app.srv.server_port), "1")
    assert "FIRST True 0" in out and "LEVELS False %d %d %d %d 0 0" % tuple(want) in out, out
    assert set(app.asked) == {"1"}


def test_unity_asks_nothing_without_the_option(unity_exe, tmp_path):
    app = _App(["Ann"], [2])
    out = UN._run(unity_exe, UN._cfg(tmp_path, app.srv.server_port), "0")
    assert "FIRST False 0" in out and "LEVELS False 0 0 0 0 0 0" in out and set(app.asked) == {None}


def test_unity_the_name_goes_before_the_row():
    s = _src("tools", "spooky_emu", "modes", "unity", "PadModes.cs")
    of = s[s.index("public static void Of(int p, out int h, out int d)"):]
    of = of[:of.index("\n    }")]
    assert "if (named != 0) h = named;" in of and of.index("CpGame") < of.index("PlayerNames.Level(p)")


# ------------------------------------------------------------------- the Godot games: Spooky, Barrels of Fun
@pytest.mark.skipif(not GD._godot(), reason="Godot is not installed here")
def test_godot_reads_each_level_and_waits(tmp_path):
    code = GD._section("# ------------------------------------------------------------------ the score feed",
                       "# ------------------------------------------------------------------ PAD-2137")
    code += "".join(GD._func(f) for f in ("font", "colour", "_screen", "_style", "_fit"))
    main = GD.HARNESS % {"code": code}
    main = main[:main.index("func _ready() -> void:")] + '''func _ready() -> void:
	for v in ['[2,0,-1,1]', '[9,-9]', '["2",1.5,null,true]', '"no"', '{}']:
		var got = nm_read(('{"rev":3,"names":["A","B","C","D"],"levels":%s}' % v).to_utf8_buffer())
		print("READ ", got["levels"])
	print("NONE ", nm_read('{"rev":3,"names":["","B"],"levels":[2,2]}'.to_utf8_buffer())["levels"])
	nm_levels = [2, 0]
	nm_start_at = 0
	lv_hc_on = true
	print("LEVEL ", nm_level(0), nm_level(1), nm_level(2), nm_level(-1))
	nm_start_at = 5
	print("ASKED ", nm_level(0))
	nm_start_at = 0
	lv_hc_on = false
	print("OFF ", nm_level(0))
	get_tree().quit()
'''
    (tmp_path / "main.gd").write_text(main, encoding="utf-8")
    (tmp_path / "main.tscn").write_text('[gd_scene load_steps=2 format=3]\n[ext_resource type="Script" path="res://main.gd" id="1"]\n'
                                        '[node name="m" type="Node"]\nscript = ExtResource("1")\n')
    (tmp_path / "project.godot").write_text('config_version=5\n[application]\nconfig/name="t"\nrun/main_scene="res://main.tscn"\n')
    got = subprocess.run([GD._godot(), "--path", str(tmp_path), "--audio-driver", "Dummy", "--headless"], capture_output=True,
                         text=True, encoding="utf-8", timeout=60, cwd=str(tmp_path))
    out = got.stdout + got.stderr
    assert re.findall(r"READ (.*)", out) == [str(w) for _v, w in ODD], out
    assert "NONE [0, 2]" in out and "LEVEL 2000" in out and "ASKED 0" in out and "OFF 0" in out, out


def test_godot_the_name_goes_before_the_row_and_the_save_waits():
    s = _src("tools", "spooky_emu", "modes", "godot", "pad_modes.gd")
    assert "\tvar named := nm_level(p)" in s and "\tif named != 0:\n\t\th = named\n" in s
    assert "if lv_hc_on and nm_start_at != 0 and Time.get_ticks_msec() - nm_start_at <= NM_TURN_MS:\n\t\treturn" in s


# ------------------------------------------------------------------- the app
def test_the_phone_names_each_makers_own_tab():
    from pinball_decryptor.webui import phone_host as H
    assert "Handicap per player" in H.NO_HANDICAP and "Handicap on the Play options tab" in H.NO_HANDICAP_MAKERS
