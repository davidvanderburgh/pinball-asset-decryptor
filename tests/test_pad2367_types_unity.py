"""PAD-2367: game_type, game_over and score_table in the Unity runtime: its own menu (Practice, PadModes.cs) and
PadTypes.cs, built with mcs against a stand-in game. Skipped where there is no mcs and mono."""
import glob
import os
import re
import shutil
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UNITY = os.path.join(ROOT, "tools", "spooky_emu", "modes", "unity")

STANDIN = r"""
using System; using System.Collections.Generic; using System.Globalization; using System.IO; using System.Linq;
using System.Text; using System.Threading;
public class CMode { public string File, Name, Title; public Dictionary<string, string> K = new Dictionary<string, string>();
    public bool Challenge, Running; public int RunPlayer; public long Total;
    public string Get(string k, string d) { string v; return K.TryGetValue(k, out v) && v.Length > 0 ? v : d; } }
public static class PadTime { public static float Now = 1f; }
public static class Loader { public static void Log(string s) { Console.WriteLine("LOG " + s); } }
public static class Mathf { public static int CeilToInt(float f) { return (int)Math.Ceiling(f); }
    public static int Clamp(int v, int a, int b) { return v < a ? a : v > b ? b : v; } }
public class PadRuntime { public List<CMode> All = new List<CMode>();
    public bool ValidSeen;
    public static Dictionary<string, string> TitleKeys = new Dictionary<string, string>();
    public static bool Attract { get { return !Glue.HasPlayers(); } }
    public void StartMode(CMode m) { m.Running = true; m.Total = 0; m.RunPlayer = Glue.P; Console.WriteLine("STARTS " + m.Name); }
    public void Stop(CMode m, long total) { m.Running = false; m.Total = total; Types.Ran(m); } }
public class Panel { public static string Now = "";
    public void Page(CMode m, string v, string h, string n = "") { Now = m.Title + " / " + v + " / " + h; Console.WriteLine("PANEL " + Now); }
    public void Show(bool on) { if (!on) Now = ""; } }
public class TablePanel { public void Show(bool on) { if (!on) Console.WriteLine("TABLE off"); }
    public void Set(ScoreTable t, int lit) { Console.WriteLine("TABLE " + string.Join(",", t.Rows.Select(x => x.Value + "=" + x.Key).ToArray()) + " lit " + lit); } }
public static class Files { public static int[] Box(string s) { return s.Split(' ').Select(int.Parse).ToArray(); }
    public static void Board(PadRuntime r, CMode m, List<KeyValuePair<string, int[]>> p) { Console.WriteLine("PICTURE " + (p == null ? "off" : p[0].Key)); } }
public static class PadVideo { public static bool Any() { return false; } }
public static class Coop { public static bool Up = false; }
public static class Boards { public static string Hold(string mode) { return null; } }      // PAD-2629: no weekly challenge
public static class OwnModes { public static bool Has(string id) { return false; } public static bool Running(string id) { return false; }
    public static void Start(string id) { } public static void SaveOff() { } }      // the game's own modes in the Practice menu: none here
public static class PadAttract { public static bool Up = false; public static void Drop(string why) { } }
public static class PadLevels { public static bool PrOn; public static int PrEn = 1, PrSave = 5, PrQuit = 10;
    public static string SettingsPath(string d) { return Path.Combine(d, "settings.txt"); } }
public static class PadPage { public static bool IsReady = true, IsOpen; public static int LeftSw = 1, RightSw = 2;
    public static CMode Style = new CMode(); }
public static class Glue { public static int P, B, Players, Extra; public static bool L, R; public static string Did = "";
    public static bool HasPlayers() { return Players > 0; } public static int Player() { return P; } public static int Ball() { return B; }
    public static bool SwitchHeld(int n) { return n == 1 ? L : R; }
    public static string LastBall() { Did += "last "; return "ok"; } public static void LastBallUndo() { Did += "undo "; }
    public static void FlippersOff() { Did += "off "; } public static void FlippersOn() { Did += "on "; }
    public static void BallSaveOff(int s) { Did += "nosave "; } public static string BallSave(int a, int b) { Did += "save "; return "ok"; }
    public static int ExtraBallsLeft() { return Extra; } public static void NoExtra() { Extra = 0; Did += "noextra "; } }
static class Main_ {
    static PadRuntime r = new PadRuntime();
    static void Frame() { Practice.Tick(r); Types.Tick(); }
    static void Keys(bool l, bool rt) { Glue.L = l; Glue.R = rt; Frame(); PadTime.Now += 0.05f; }
    static void Tap(bool l, bool rt) { Keys(l, rt); Keys(false, false); }
    static void Say(string s) { Console.WriteLine("SAY " + s); }
    static CMode M(string n, params string[] kv) { var m = new CMode { File = n + ".mode", Name = n };
        for (int i = 0; i < kv.Length; i += 2) m.K[kv[i]] = kv[i + 1]; r.All.Add(m); return m; }
    static void Menu(int steps) { Keys(true, true); PadTime.Now += 1.6f; Keys(true, true); Keys(false, false); for (int i = 0; i < steps; i++) Tap(false, true); }
    // PAD-2372: tests/test_pad2372_types_and_folders.py's layout
    static void Folders() {
        r.All.Clear(); Types.All.Clear();
        M("1_final", "title", "FINAL", "game_type", "FINAL BATTLE CHALLENGE", "game_over", "yes");
        M("2_plain", "title", "PLAIN", "game_type", "PLAIN GAME");
        PadRuntime.TitleKeys["practice_row"] = "0 type PLAIN GAME | PLAIN ONE\n0 folder | CHALLENGES\n1 type FINAL BATTLE CHALLENGE\n1 mode 1_final";
        Types.Load(r, new Dictionary<string, string>(), ".");
        Menu(0);
        for (int i = 0; i < 4; i++) { Say(Panel.Now); Tap(false, true); }
        Tap(false, true); Tap(false, true); Tap(true, true);
        for (int i = 0; i < 3; i++) { Say(Panel.Now); Tap(false, true); }
        Glue.Players = 1; Practice.GameStart(r);
        Say("type " + (Types.Game == null ? "" : Types.Game.Name) + " practice " + (Practice.Game == null ? "" : Practice.Game.Name));
    }
    // PAD-2491: score tables with no game type anywhere
    static void Play(string practice, params object[] runs) {
        Glue.Players = 2; Practice.GameStart(r);
        if (practice.Length > 0) Practice.Game = r.All.First(x => x.Name == practice);
        for (int i = 0; i < runs.Length; i += 3) {
            var m = r.All.First(x => x.Name == (string)runs[i]);
            Glue.P = (int)runs[i + 1]; r.StartMode(m); r.Stop(m, (int)runs[i + 2]);
        }
        Practice.GameEnd(); Glue.Players = 0; Frame();
    }
    static void Tables() {
        r.All.Clear();
        M("hunt", "score_table", "2", "score_table_seconds", "2");
        M("dive", "score_table", "3", "score_table_seconds", "2");
        M("none");
        Types.Load(r, new Dictionary<string, string> { { "attract_champions", "off" } }, ".");
        Say("any " + Types.Any + " tables " + Types.Tables);
        Play("", "hunt", 0, 5000, "hunt", 0, 3000, "dive", 0, 800, "none", 0, 9999, "hunt", 1, 60, "dive", 1, 900);
        Say("ask " + Panel.Now); for (int i = 0; i < 3; i++) Tap(true, true); Frame();
        Say("ask " + Panel.Now); for (int i = 0; i < 3; i++) Tap(true, true);
        Thread.Sleep(2100); Frame(); Frame(); Say("up " + Types.Up);
        Thread.Sleep(2100); Frame(); Say("up " + Types.Up);
        Play("hunt", "hunt", 0, 9000); Say("practice " + Types.Entering); Practice.Game = null;
        Play("", "hunt", 0, 5600, "hunt", 1, 8000, "hunt", 0, 70); Say("ask " + Panel.Now);
        for (int i = 0; i < 3; i++) Tap(true, true); Frame(); Say("ask " + Panel.Now);
        for (int i = 0; i < 3; i++) Tap(true, true); Frame(); Say("asking " + Types.Entering);
    }
    static void Main(string[] a) {
        var final = M("final", "game_type", "FINAL BATTLE", "game_over", "yes", "score_table", "2", "score_table_seconds", "2", "score_table_picture", "t.png");
        var rush = M("rush", "game_type", "RUSH GAME", "score_table", "3", "score_table_seconds", "2");
        M("plain");
        var title = new Dictionary<string, string> { { "game_type_picture", "menu.png" } };
        PadLevels.PrOn = a[1] != "alone";
        Types.Load(r, title, a[0]);
        if (a[1] == "folders") { Folders(); return; }
        if (a[1] == "tables") { Directory.SetCurrentDirectory(a[0]); Tables(); return; }
        Menu(1); Say("one " + Panel.Now);
        Tap(false, true); Say("two " + Panel.Now);
        Tap(false, true); Say("three " + Panel.Now);
        if (PadLevels.PrOn) { Tap(true, false); }
        Tap(true, false); if (!PadLevels.PrOn) Tap(true, false); 
        Say("back " + Panel.Now);
        // two players, a ball each at FINAL BATTLE
        Glue.Players = 2; Practice.GameStart(r); Glue.B = 1; Glue.Extra = 1;
        for (int p = 0; p < 2; p++) {
            Glue.P = p; Practice.BallStart(r); Say("runs " + final.Running + " draining " + (Practice.Draining != null)); Frame();
            r.Stop(final, 5000 + 1000 * p); Frame(); PadTime.Now += 1.6f; Frame();
            Say("draining " + (Practice.Draining != null)); Practice.BallEnd(); Say("draining " + (Practice.Draining != null));
        }
        Practice.GameEnd(); Glue.Players = 0; Say("did " + Glue.Did); Glue.Did = "";
        Frame(); Say("ask " + Panel.Now);
        Tap(false, true); Keys(true, false); Keys(true, true); Keys(false, true); Keys(false, false); Say("b " + Panel.Now);
        Tap(true, false); Tap(true, true); Say("a " + Panel.Now);
        for (int i = 0; i < 1; i++) Tap(true, false);
        Tap(true, true); Say("back one " + Panel.Now);
        Tap(false, true); Tap(true, true); Tap(true, true); Frame(); Say("second " + Panel.Now);
        // Start before player 2 is done: kept as typed
        Tap(true, true); Glue.Players = 1; Practice.GameStart(r); Say("normal " + (Types.Game == null));
        Practice.GameEnd(); Glue.Players = 0;
        // RUSH: a game type that is a normal game: the first ball only
        Menu(2); Say("menu " + Panel.Now);
        Glue.Players = 1; Glue.P = 0; Practice.GameStart(r); Practice.BallStart(r); r.Stop(rush, 700); Practice.BallEnd();
        Practice.BallStart(r); Glue.B = 2; Practice.BallStart(r); Practice.BallEnd(); Practice.GameEnd(); Glue.Players = 0;
        Say("did " + Glue.Did);
        Frame(); for (int i = 0; i < 3; i++) Tap(true, true);
        Thread.Sleep(2100); Frame();
        Say("up " + Types.Up);
    }
}
"""


def _class(src, name):
    return re.search(r"^public (?:static )?class %s \{.*?^\}" % name, src, re.M | re.S).group(0)


@pytest.fixture(scope="module")
def play(tmp_path_factory):
    if not (sys.platform.startswith("linux") and shutil.which("mcs") and shutil.which("mono")):
        pytest.skip("no mcs and mono here (apt install mono-mcs mono-runtime)")
    d = tmp_path_factory.mktemp("types")
    with open(os.path.join(UNITY, "PadModes.cs"), encoding="utf-8") as f:
        src = f.read()
        menu = _class(src, "PadMenu") + "\n" + _class(src, "Practice")
    with open(os.path.join(UNITY, "PadTypes.cs"), encoding="utf-8") as f:
        types = f.read()
    (d / "t.cs").write_text("\n".join([STANDIN, menu, _class(types, "ScoreTable"), _class(types, "Types")]))
    got = subprocess.run(["mcs", "-nologo", "-out:" + str(d / "t.exe"), str(d / "t.cs")], capture_output=True, text=True)
    assert got.returncode == 0, got.stdout + got.stderr

    def go(folder, how):
        r = subprocess.run(["mono", str(d / "t.exe"), str(folder), how], capture_output=True, text=True, timeout=60)
        assert r.returncode == 0, r.stdout + r.stderr
        return r.stdout
    return go


def test_a_challenge_game_from_the_menu_to_the_score_table(play, tmp_path):
    out = play(tmp_path, "alone")
    say = [x[4:] for x in out.splitlines() if x.startswith("SAY ")]
    hint = " / FLIPPERS TO CHOOSE - START TO PLAY   30"
    assert say[:4] == ["one GAME TYPE  (2 of 3) / FINAL BATTLE" + hint, "two GAME TYPE  (3 of 3) / RUSH GAME" + hint,
                       "three GAME TYPE  (1 of 3) / NORMAL GAME" + hint, "back GAME TYPE  (2 of 3) / FINAL BATTLE" + hint], out
    assert say[4:10] == ["runs True draining False", "draining True", "draining False"] * 2, out
    # each player's ball is the last, no extra ball, no ball save; the game's own ball count is put back
    assert say[10] == "did noextra last off nosave on last off nosave on undo ", out
    ask = " / FLIPPERS: CHOOSE   BOTH: TAKE IT"
    assert say[11:16] == ["ask PLAYER 1 - PLACE 2 / [A]  -  -" + ask, "b PLAYER 1 - PLACE 2 / B  [B]  -" + ask,
                          "a PLAYER 1 - PLACE 2 / B  A  [A]" + ask, "back one PLAYER 1 - PLACE 2 / B  [<]  -" + ask,
                          "second PLAYER 2 - PLACE 1 / [A]  -  -" + ask], out
    assert (tmp_path / "pad_scores_final.txt").read_text().splitlines()[1:] == ["6000 A", "5000 BAA"]
    assert "PICTURE menu.png" in out and out.count("STARTS final") == 2
    # a game type without game_over: a normal game, the mode on the first ball only
    assert "normal True" in say and out.count("STARTS rush") == 1 and say[-2:] == ["did ", "up False"], out
    assert "TABLE AAA=700 lit 0" in out and out.rstrip().splitlines()[-2] == "TABLE off"
    # the next power on reads the places back
    assert "PLAYER 1 - PLACE" in play(tmp_path, "alone")


def test_tables_of_modes_in_an_ordinary_game(play, tmp_path):
    """PAD-2491: no game_type: both modes keep their best runs, a player types the initials once for all the places."""
    out = play(tmp_path, "tables")
    say = [x[4:].replace(" / FLIPPERS: CHOOSE   BOTH: TAKE IT", "") for x in out.splitlines() if x.startswith("SAY ")]
    assert say == ["any False tables True", "ask PLAYER 1 - PLACE 1 / [A]  -  -", "ask PLAYER 2 - PLACE 1 / [A]  -  -",
                   "up True", "up False", "practice False", "ask PLAYER 1 - PLACE 2 / [A]  -  -",
                   "ask PLAYER 2 - PLACE 1 / [A]  -  -", "asking False"], out
    shown = [x for x in out.splitlines() if x.startswith("TABLE ") and x != "TABLE off"]
    assert shown[:2] == ["TABLE AAA=5000,AAA=60 lit 1", "TABLE AAA=900,AAA=800 lit 0"], out
    assert (tmp_path / "pad_scores_hunt.txt").read_text().splitlines()[1:] == ["8000 AAA", "5600 AAA"]


def test_practice_shares_the_menu(play, tmp_path):
    say = [x for x in play(tmp_path, "practice").splitlines() if x.startswith("SAY three")]
    assert say == ["SAY three GAME TYPE  (4 of 6) / PRACTICE: FINAL / FLIPPERS TO CHOOSE - START TO PLAY   30"]


@pytest.mark.parametrize("dll", sorted(glob.glob(os.path.join(UNITY, "prebuilt", "*", "PadModes.dll"))))
def test_every_dll_carries_the_game_types(dll):
    with open(dll, "rb") as f:
        b = f.read()
    for s in ("score_table_every", "PLAYER ", "pad_scores_", "game_type_hint"):
        assert s.encode("utf-16-le") in b, dll
