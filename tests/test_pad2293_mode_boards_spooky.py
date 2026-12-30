"""PAD-2293: mode boards on Spooky's three runtimes (P-ROC Python 2, Godot, Unity) and Barrels of Fun's (Godot): two
machines post to one real board server; what does not count is not posted; a refused post is not sent again."""
import glob
import hashlib
import hmac
import os
import re
import shutil
import subprocess
import sys
import textwrap
import time

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

import test_pad2130_spooky_godot as G                                   # noqa: E402
import test_pad2130_spooky_proc as P                                    # noqa: E402
from test_pad2293_mode_boards_makers import Server, server2             # noqa: E402,F401  (server2: a fixture)

UNITY = os.path.join(ROOT, "tools", "spooky_emu", "modes", "unity", "PadModes.cs")
PY27 = shutil.which("python2.7") or next(iter(glob.glob(
    "/var/tmp/pad_ap/mamba/pkgs/https/conda.anaconda.org/conda-forge/linux-64/python-2.7*/bin/python2.7")), None)
MODE = "name = KAIJU RUSH\nstart = %s\nseconds = 20\ncomplete = 3\nshots = %s\npoints = 1000\nbonus = 2000\n"
REFUSED = [({"key": "0" * 64}, 403, "does not know this machine or its key"), ({"rules": "b" * 16}, 409, "other rules")]


@pytest.fixture
def server(tmp_path):
    s = Server(tmp_path)
    yield s
    s.close()


def _wait(ok, secs=15):
    end = time.monotonic() + secs
    while not ok() and time.monotonic() < end:
        time.sleep(0.05)
    assert ok()


# ---- P-ROC ---------------------------------------------------------------------------------------------------------------
def _proc(tmp_path, monkeypatch, cfg, title="", after=None, hits=3):
    """One game of one player: the mode starts, is hit `hits` times, the ball and the game end -> (module, log text())."""
    log = tmp_path / "padmodes.log"
    d = tmp_path / "game" / "pad" / "modes"
    d.mkdir(parents=True, exist_ok=True)
    (d / "scorefeed.cfg").write_text(cfg)
    pm, r, game, _d, clock = P._setup(tmp_path, monkeypatch, title, {"rush.mode": MODE % ("leftInlane", "slingRight")})
    game.players = [game.player]
    game.player.score = 0
    pm._state["boards"] = pm.make_boards(str(d))
    if after:
        after(pm)
    r.pad_feed("game_start")
    r.pad_switch(P._Sw("leftInlane"))
    clock[0] += 7
    for _i in range(hits):
        r.pad_switch(P._Sw("slingRight"))
    r.evt_ball_ending([False, False]) if r.evt_ball_ending.__code__.co_argcount > 1 else r.evt_ball_ending()
    game.players = []
    r.evt_game_ending()
    return pm, lambda: log.read_text()


def test_proc_two_machines_one_board_with_the_feed_off(server, tmp_path, monkeypatch):
    _pm, log = _proc(tmp_path, monkeypatch, "off\ntitle R 1.0\nport r 1.0\n" + server.line(0))
    _wait(lambda: server.rows())
    [(machine, player, points, won, secs)] = server.rows()
    assert (machine, player, won, secs) == ("Shop", 1, True, 7) and points >= 3000
    [(status, post)] = server.posts
    assert status == 200 and post["game"] == "R 1.0" and post["scores"] == [points] and post["game_type"] == "standard"
    _proc(tmp_path, monkeypatch, "off\n" + server.line(1), hits=1)
    _wait(lambda: len(server.rows()) == 2)
    assert server.rows()[1][0] == "Basement" and server.rows()[1][3] is False
    _wait(lambda: "posted to the board of KAIJU RUSH" in log())
    assert not any(i["key"] in log() for i in server.invites)


def test_proc_a_mode_on_two_boards_posts_to_both(server, server2, tmp_path, monkeypatch):  # noqa: F811
    _pm, log = _proc(tmp_path, monkeypatch, "off\n" + server.line(0) + server2.line(1))
    _wait(lambda: server.rows() and server2.rows())
    assert server.rows()[0][1:] == server2.rows()[0][1:] and log().count("best run of KAIJU RUSH") == 1


@pytest.mark.parametrize("over, status, why", REFUSED)
def test_proc_a_wrong_key_or_an_edited_copy_is_refused_once(server, tmp_path, monkeypatch, over, status, why):
    _pm, log = _proc(tmp_path, monkeypatch, server.line(0, **over))
    _wait(lambda: "DROPPED" in log())
    assert why in log() and [p[0] for p in server.posts] == [status] and server.rows() == []


@pytest.mark.parametrize("title, after, why", [
    ("handicap = -1\n", None, "does not count - the player has a handicap"),
    ("difficulty = easy\n", None, "does not count - Custom Mode Difficulty is not Medium"),
    ("", lambda pm: pm.PRACTICE.update(game="x"), None)])
def test_proc_what_does_not_count(server, tmp_path, monkeypatch, title, after, why):
    _pm, log = _proc(tmp_path, monkeypatch, server.line(0), title, after)
    time.sleep(0.5)
    assert server.posts == [] and (why is None or why in log())


def test_proc_a_coop_game_is_not_for_a_board(server, tmp_path, monkeypatch):
    monkeypatch.setenv("PAD_MODES_LOG", str(tmp_path / "padmodes.log"))
    pm = P._load("pad_proc_t2293", P.PROC)
    (tmp_path / "scorefeed.cfg").write_text(server.line(0) + "board nonsense\n")
    b = pm.make_boards(str(tmp_path))
    for coop, comp in ((1, 0), (2, 0), (0, 1)):
        b.game_start(coop, comp)
        b.result("KAIJU RUSH", 1, 5000, True, 9, None)
        b.game_end([5000, 100], 2, False)
    _wait(lambda: server.rows())
    text = (tmp_path / "padmodes.log").read_text()
    assert [p[1]["game_type"] for p in server.posts] == ["competition"]
    assert "was a cooperation game" in text and "was a team game" in text and "a board line was left out" in text


@pytest.mark.skipif(not PY27, reason="no Python 2.7, the games' own, here")
def test_proc_on_the_games_own_python(server, tmp_path):
    (tmp_path / "scorefeed.cfg").write_text(server.line(0))
    (tmp_path / "t.py").write_text(textwrap.dedent("""
        import imp, sys, time, types
        try:
            import ctypes
        except ImportError:      # a Python 2.7 copied without its libffi: only the video modes use it
            sys.modules["ctypes"] = types.ModuleType("ctypes")
        pm = imp.load_source("pm", sys.argv[1])
        b = pm.make_boards(sys.argv[2])
        b.game_start(0, 0)
        b.result("KAIJU RUSH", 1, 5000, True, 9.7, None)
        b.game_end([6000], 1, False)
        time.sleep(3)
        """))
    p = subprocess.run([PY27, str(tmp_path / "t.py"), P.PROC, str(tmp_path)], capture_output=True, text=True, timeout=60,
                       env=dict(os.environ, PAD_MODES_LOG=str(tmp_path / "l.log"), PYTHONDONTWRITEBYTECODE="1"))
    assert p.returncode == 0, p.stderr
    assert server.rows() == [("Shop", 1, 5000, True, 9)]


# ---- Godot: the whole runtime on stand-ins --------------------------------------------------------------------------------
DRIVER = """
    extends Node
    var P = null
    func play(player, hits):
        Game.current_player_index = player
        Game.current_player = Game.players[player]
        Game.ball += 1
        Game.ball_started.emit(false)
        Warden.sw_active.emit(22)
        for i in hits:
            Warden.sw_active.emit(18)
            Warden.sw_inactive.emit(18)
        P._board_tick()
        Game.ball_ending.emit()
    func _ready():
        P = get_node("/root/PadModes")
        print("STORY sign %s" % P.board_sign("SIGNKEY".hex_decode(), "abc".to_utf8_buffer()))
        for what in OS.get_cmdline_user_args():
            Game.players = [Game.new_player(), Game.new_player()]
            Game.gameplay_active = true
            Game.game_started.emit()
            P.co_game = 1 if what == "coop" else 0
            P.cp_game = what == "competition"
            play(0, 3)
            play(1, 1)
            if what == "practice":
                P.pr_game = {}
            Game.gameplay_active = false
            Game.current_player = null
            Game.players = []
            Game.game_ended.emit()
            P.pr_game = null
        await get_tree().create_timer(3.0).timeout
        get_tree().quit()
""".replace("SIGNKEY", "0f" * 32)


@pytest.fixture(scope="module")
def godot():
    g = G._godot() if sys.platform.startswith("linux") else None
    if g is None:
        pytest.skip("no Godot 4 on this Linux (PAD_GODOT, or godot on PATH)")
    return g


def _godot_game(godot, tmp_path, monkeypatch, cfg, *games, title=""):
    root = tmp_path / ("g%d" % len(list(tmp_path.glob("g*"))))
    root.mkdir()
    monkeypatch.setattr(G, "DRIVER", DRIVER)
    monkeypatch.setattr(G, "TITLE", title)
    monkeypatch.setattr(G, "MODES", {"1_rush.mode": MODE % ("inlane_left", "spinner"), "scorefeed.cfg": cfg})
    G._project(str(root), "pad2293_t_%d_%s" % (os.getpid(), root.name))
    run, path = godot
    got = run({"PAD_MODES_LOG": "/dev/null"}, ["--headless", "--path", path(str(root)), "--"] + list(games))
    out = got.stdout + got.stderr
    assert got.returncode == 0 and "SCRIPT ERROR" not in out and "Parse Error" not in out, out
    return out


def test_godot_two_machines_one_board_with_the_feed_off(godot, server, tmp_path, monkeypatch):
    out = _godot_game(godot, tmp_path, monkeypatch, "off\ntitle L 1.0\n" + server.line(0), "standard")
    assert "STORY sign " + hmac.new(b"\x0f" * 32, b"abc", hashlib.sha256).hexdigest() in out
    [(status, post)] = server.posts
    assert status == 200 and post["game"] == "L 1.0" and len(post["scores"]) == 2, out
    assert [(r["player"], r["won"]) for r in post["results"]] == [(1, True), (2, False)]
    assert post["results"][0]["points"] == post["scores"][0] >= 3000
    out += _godot_game(godot, tmp_path, monkeypatch, "off\n" + server.line(1), "competition")
    assert {r[0] for r in server.rows()} == {"Shop", "Basement"} and server.posts[1][1]["game_type"] == "competition"
    assert "posted to the board of KAIJU RUSH" in out and not any(i["key"] in out for i in server.invites)


def test_godot_a_mode_on_two_boards_posts_to_both(godot, server, server2, tmp_path, monkeypatch):  # noqa: F811
    out = _godot_game(godot, tmp_path, monkeypatch, "off\n" + server.line(0) + server2.line(1), "standard")
    assert len(server.posts) == len(server2.posts) == 1, out
    assert server.rows()[0][1:] == server2.rows()[0][1:] and server.rows()[0][3] is True


def test_godot_what_does_not_count_or_is_refused(godot, server, tmp_path, monkeypatch):
    out = _godot_game(godot, tmp_path, monkeypatch, server.line(0) + "board nonsense\n", "coop", "practice")
    assert server.posts == [] and "was a cooperation game" in out and "a board line was left out" in out
    out = _godot_game(godot, tmp_path, monkeypatch, server.line(0), "standard", title="handicap = -1 0\n")
    assert "player 1's run of KAIJU RUSH does not count - the player has a handicap" in out
    assert [r["player"] for r in server.posts[0][1]["results"]] == [2]
    out = _godot_game(godot, tmp_path, monkeypatch, server.line(0, key="0" * 64), "standard")
    assert server.posts[1][0] == 403 and len(server.posts) == 2 and REFUSED[0][2] in out and "DROPPED" in out


# ---- Unity: the feed and the boards out of PadModes.cs, on a stand-in game ------------------------------------------------
STANDIN = r"""
using System; using System.Collections.Generic; using System.Globalization; using System.IO; using System.Linq;
using System.Text;
public class CMode { public string Name; public long Total; public int RunPlayer; public float StartedAt; }
public static class Time { public static float unscaledTime = 0f; }
public static class PadTime { public static float Now { get { return Time.unscaledTime; } } }
public static class Loader { public static void Log(string s) { lock (typeof(Loader)) Console.WriteLine(s); } }
public static class Practice { public static object Game; }
public class PlayerNames { public static PlayerNames On; public static void Make(string h, int p) {} public void GameStart() {}
    public void BallStart(int p) {} public static string Json(int n) { return ""; } public void Answered(string e, int c, byte[] b) {} public bool Fetch() { return false; } }
public static class Coop { public static int Game; public static bool CountNameOk(string n) { return true; } }
public static class PadLevels { public static int CpGame, H, D = 2; public static bool HcOn; public static string Signed(int v) { return v.ToString("+0;-0;0"); } public static void Of(int p, out int h, out int d) { h = H; d = D; } }
public static class Glue { public static int P; public static int NumPlayers() { return P + 1; } public static long S; public static bool HasPlayers() { return true; }
    public static int Player() { return P; } public static long PlayerScore() { return S; } }
static class Main_ {
    static void Play(int p, long total, bool won) {
        Glue.P = p; Glue.S = total + 500; Boards.On.Read();
        var m = new CMode { Name = "KAIJU RUSH", Total = total, RunPlayer = p, StartedAt = Time.unscaledTime };
        Time.unscaledTime += 12.9f;
        Boards.On.Result(m, won);
    }
    static void Main(string[] a) {
        var k = new byte[32]; for (int i = 0; i < 32; i++) k[i] = 15;
        Console.WriteLine("SIGN " + Boards.Sign(k, Encoding.ASCII.GetBytes("abc")));
        Feed.Make(a[0]); Boards.Make(a[0]);
        foreach (string g in a.Skip(1)) {
            Coop.Game = g == "coop" ? 1 : 0; PadLevels.CpGame = g == "competition" ? 1 : 0;
            PadLevels.H = g == "handicap" ? -1 : 0; PadLevels.D = g == "easy" ? 1 : 2;
            Practice.Game = g == "practice" ? new object() : null;
            Glue.P = 0; Glue.S = 0;
            Boards.On.GameStart();
            Play(0, 3000, false); Play(0, 5000, true); Play(0, 4000, true); Play(1, 2000, false);
            Boards.On.GameEnd();
        }
        System.Threading.Thread.Sleep(2500);
    }
}
"""


@pytest.fixture(scope="module")
def unity(tmp_path_factory):
    if not (sys.platform.startswith("linux") and shutil.which("mcs") and shutil.which("mono")):
        pytest.skip("no mcs and mono here (apt install mono-mcs mono-runtime)")
    with open(UNITY, encoding="utf-8") as f:
        src = f.read()
    parts = [re.search(r"^public class %s \{.*?^\}" % n, src, re.M | re.S).group(0) for n in ("Feed", "Boards")]
    d = tmp_path_factory.mktemp("unity")
    (d / "t.cs").write_text(STANDIN + "\n".join(parts))
    got = subprocess.run(["mcs", "-nologo", "-out:" + str(d / "t.exe"), str(d / "t.cs")], capture_output=True, text=True)
    assert got.returncode == 0, got.stdout + got.stderr

    def play(cfg, *games):
        (d / "scorefeed.cfg").write_text(cfg)
        r = subprocess.run(["mono", str(d / "t.exe"), str(d)] + list(games), capture_output=True, text=True, timeout=60)
        assert r.returncode == 0, r.stderr
        return r.stdout
    return play


def test_unity_two_machines_one_board_with_the_feed_off(unity, server):
    out = unity("off\ntitle S 1.0\nport s 1.0\n" + server.line(0), "standard")
    assert "SIGN " + hmac.new(b"\x0f" * 32, b"abc", hashlib.sha256).hexdigest() in out
    [(status, post)] = server.posts
    assert status == 200 and post["game"] == "S 1.0" and post["scores"] == [5500, 2500]
    assert post["results"][0] == {"player": 1, "points": 5000, "won": True, "seconds": 12}
    out += unity(server.line(1), "competition")
    assert {r[0] for r in server.rows()} == {"Shop", "Basement"} and server.posts[1][1]["game_type"] == "competition"
    assert "posted to the board of KAIJU RUSH" in out and not any(i["key"] in out for i in server.invites)


def test_unity_a_mode_on_two_boards_posts_to_both(unity, server, server2):  # noqa: F811
    out = unity("off\n" + server.line(0) + server2.line(1), "standard")
    assert len(server.posts) == len(server2.posts) == 1, out
    assert server.rows()[0][1:] == server2.rows()[0][1:] == (1, 5000, True, 12)


def test_unity_what_does_not_count_or_is_refused(unity, server):
    out = unity(server.line(0) + "board nonsense\n", "coop", "practice", "handicap", "easy")
    assert server.posts == [] and "was a cooperation game" in out and "a board line was left out" in out
    assert "the player has a handicap" in out and "Custom Mode Difficulty is not Medium" in out
    for over, status, why in REFUSED:
        out = unity(server.line(0, **over), "standard")
        assert server.posts[-1][0] == status and why in out and "DROPPED" in out
    assert len(server.posts) == 2 and server.rows() == []


def test_unity_boards_are_wired_into_the_game_in_order():
    with open(UNITY, encoding="utf-8") as f:
        src = f.read()
    end = src[src.index("public void OnGameEnd()"):]
    assert end.index("EndModes();") < end.index("Boards.On.GameEnd()") < end.index("Coop.GameEnd()") < end.index("Practice.GameEnd()")
    assert "m.RunPlayer = Glue.Player();" in src and "Boards.On.Result(m, won);" in src and "Boards.Make(Dir);" in src
    for dll in glob.glob(os.path.join(os.path.dirname(UNITY), "prebuilt", "*", "PadModes.dll")):
        with open(dll, "rb") as f:
            assert "X-PAD-Sign: ".encode("utf-16-le") in f.read(), dll
