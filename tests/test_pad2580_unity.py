"""PAD-2580: chat's vote on Spooky's Unity games. PadChat.cs and PadModes.cs's Feed compiled with Mono against a stand-in for
the few Unity classes and game calls they use, and run against a server that answers as the app does. What a win does to
the real games, and the look of the panel, are proven on the emulator."""
import http.server
import json
import os
import re
import shutil
import subprocess
import sys
import threading

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_pad2555_chat_runtime import answers  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UNITY = os.path.join(ROOT, "tools", "spooky_emu", "modes", "unity")

STAND_IN = r"""
using System; using System.Collections.Generic; using System.Globalization; using System.IO; using System.Linq;
using System.Reflection; using System.Text; using UnityEngine; using UnityEngine.UI; using PadModes;
namespace UnityEngine {
  public class Object { public static void DontDestroyOnLoad(object o) {} }
  public struct Vector2 { public float x, y; public Vector2(float a, float b) { x = a; y = b; } }
  public struct Color { public float r, g, b, a; }
  public static class Mathf { public static float Clamp01(float v) { return Math.Max(0, Math.Min(1, v)); } }
  public static class Screen { public static int width = 1920, height = 1080; }
  public static class Time { static readonly System.Diagnostics.Stopwatch w = System.Diagnostics.Stopwatch.StartNew();
    public static float realtimeSinceStartup { get { return w.ElapsedMilliseconds / 1000f; } } }
  public class Component : Object { public GameObject gameObject; public Transform transform { get { return gameObject.transform; } }
    public T GetComponent<T>() where T : Component, new() { return gameObject.GetComponent<T>(); } }
  public class Transform { public Transform parent; public GameObject gameObject; public void SetParent(Transform t, bool b) { parent = t; } 
    public static implicit operator Transform(RectTransform r) { return r.gameObject.transform; } }
  public class GameObject : Object { public string name; public bool on = true; public Transform transform = new Transform();
    readonly List<Component> all = new List<Component>();
    public GameObject(string n) { name = n; transform.gameObject = this; }
    public T AddComponent<T>() where T : Component, new() { var c = new T { gameObject = this }; all.Add(c); return c; }
    public T GetComponent<T>() where T : Component, new() { return all.OfType<T>().FirstOrDefault() ?? AddComponent<T>(); }
    public bool activeSelf { get { return on; } }
    public void SetActive(bool v) { if (name == "pad_chat" && v != on) Console.WriteLine("PANEL " + (v ? "up" : "down")); on = v; } }
  public class RectTransform : Component { public Vector2 anchorMin, anchorMax, pivot, anchoredPosition, sizeDelta; }
  public enum RenderMode { ScreenSpaceOverlay }
  public class Canvas : Component { public RenderMode renderMode; public int sortingOrder; }
  public class CanvasGroup : Component { public float alpha; }
}
namespace UnityEngine.UI {
  public class CanvasScaler : Component { public enum ScaleMode { ScaleWithScreenSize } public enum ScreenMatchMode { Expand }
    public ScaleMode uiScaleMode; public ScreenMatchMode screenMatchMode; public Vector2 referenceResolution; }
  public class Image : Component { public Color color; public bool raycastTarget; public RectTransform rectTransform { get { return GetComponent<RectTransform>(); } } }
}
namespace TMPro {
  public enum TextAlignmentOptions { Midline, MidlineLeft, MidlineRight } public enum TextOverflowModes { Overflow } public enum FontStyles { Bold }
  public class TextMeshProUGUI : Component { public TextAlignmentOptions alignment; public TextOverflowModes overflowMode; public FontStyles fontStyle;
    public bool raycastTarget, richText, enableWordWrapping; public float fontSize; public Color color; string t = "";
    public RectTransform rectTransform { get { return GetComponent<RectTransform>(); } }
    public Vector2 GetPreferredValues(string s) { return new Vector2(s.Length * fontSize * 0.6f, fontSize); }
    public string text { get { return t; } set { if (t != value) Console.WriteLine("TEXT " + gameObject.name + " " + value); t = value; } } }
}
public static class Loader { public static void Log(string s) { Console.WriteLine("LOG " + s); } }
public static class Panel { public static void Plain(object t) {} public static Color Colour(string s) { return new Color(); } }
public static class PadLevels { public static int CpGame; public static bool HcOn; public static string Signed(int v) { return v.ToString("+0;-0;0"); } }
public static class PadVideo { public static bool On; public static bool Any() { return On; } }
public static class Practice { public static object Game; }
public static class Coop { public static int Game; public static bool CountNameOk(string s) { return true; } }
public class PlayerNames { public static PlayerNames On; public static void Make(string h, int p) {} public static string Json(int n) { return ""; }
  public void GameStart() {} public void BallStart(int p) {} public void Answered(string e, int c, byte[] b) {} public bool Fetch() { return false; } }
public class CMode { public string Name, Title0, Pending; public bool Running, Carried, Challenge, AtShot; }
public class Board { public object Menu; }
public class PadRuntime {
  public List<CMode> All = new List<CMode>(); public object Challenge; public bool Live, Tilted; public Board Blocks; public string No;
  public bool Playing() { return Live; } public string Blocked(CMode m) { return No; }
  public void Earned(CMode m, string why, bool picked) { Console.WriteLine("START " + m.Name); if (m.AtShot) m.Pending = why; else m.Running = true; } }
public class Detour { public static MethodInfo Ours; static bool open; public string Name = "Board.send";
  public Detour(MethodBase game, MethodBase ours) { Ours = (MethodInfo)ours; }
  public static bool Goes { get { return Ours != null && !open; } }
  public void Call(Action a) { open = true; try { a(); } finally { open = false; } } }
public static class Glue {
  public static int P; public static int NumPlayers() { return P + 1; } public static long Points = 5000000; public static bool Lamps = true, Extra = true, Free = true;
  static void Say(string s) { Console.WriteLine("GAME " + s); }
  public static bool HasPlayers() { return true; } public static int Player() { return P; } public static int Ball() { return 1; }
  public static long PlayerScore() { return Points; } public static int BallsInPlay() { return 1; }
  public static string BallSave(int s, int n) { Say("save " + s); return "ok"; }
  public static string AddBalls(int n) { Say("ball " + n); return "ok"; }
  public static void ChatPoints(long n) { Points += n; Say("points " + n); }
  public static bool ChatExtraOk() { return Extra; } public static bool ChatExtra() { Say("extra"); return true; }
  public static bool ChatCross(bool on, bool playing) { if (on && !Free) return false; Say("cross " + on + " " + playing); return true; }
  public static void ChatLights() { if (Lamps) ChatLamps.Arm(); }
  public static bool ChatLightsOk() { return Lamps; }
  public static bool ChatDark(bool on) { Say("dark " + on); return true; }
  public static MethodInfo ChatSend() { return typeof(Glue).GetMethod("ChatPass"); }
  public static byte[] ChatBlack(byte lamp, bool over) { return new byte[] { 62, (byte)(over ? 173 : 171), lamp, 0, 0, 0 }; }
  public static void ChatPass(byte[] c) { if (Detour.Goes) Detour.Ours.Invoke(null, new object[] { c }); else Console.WriteLine("SENT " + string.Join(" ", c.Select(x => x.ToString()).ToArray())); }
}
public static class Program {
  static void Read(string file) {
    foreach (var line in File.ReadAllLines(file)) {
      var v = ChatVote.Read(Encoding.UTF8.GetBytes(line));
      Console.WriteLine(v == null ? "refused" : string.Join("|", new[] { v.Id + "", v.State, v.Left + "", v.Votes + "", v.Win + "", v.Do, v.Want ? "1" : "0", v.Chat + "" }
        .Concat(v.Opts.Select(o => o.Key + "=" + o.Value)).ToArray()));
    }
    var rnd = new Random(3); var good = Encoding.UTF8.GetBytes(File.ReadAllLines(file)[0]); const string odd = "[]{}\",:\\09-u"; int taken = 0, n = 20000;
    for (int i = 0; i < n; i++) {
      var c = good.Take(good.Length - rnd.Next(3)).ToArray();
      for (int k = rnd.Next(4); k > 0; k--) c[rnd.Next(c.Length)] = rnd.Next(2) == 1 ? (byte)odd[rnd.Next(odd.Length)] : (byte)rnd.Next(256);
      var v = ChatVote.Read(c);
      if (v != null) { taken++; if (v.Opts.Count > 4 || v.Win > v.Opts.Count) throw new Exception("bad"); }
    }
    Console.WriteLine("fuzz " + (taken > 0 && taken < n));
    Console.WriteLine(ChatVote.Read(Encoding.UTF8.GetBytes(new string('[', 100000))) == null ? "deep refused" : "deep");
  }
  static void LampsRun() {
    Action<string> send = s => Glue.ChatPass(s.Split(' ').Select(byte.Parse).ToArray());
    Console.WriteLine(ChatLamps.Dark(true));                       // not looked at yet
    ChatLamps.Arm();
    Console.WriteLine(ChatLamps.Dark(true));                       // no lamp seen
    foreach (var s in File.ReadAllLines("lamps.txt")) if (s == "dark") ChatLamps.Dark(true); else if (s == "back") ChatLamps.Dark(false); else if (s == "lost") Detour.Ours = null; else send(s);
  }
  public static void Main(string[] a) {
    if (a[0] == "read") { Read(a[1]); return; }
    if (a[0] == "lamps") { Directory.SetCurrentDirectory(a[1]); LampsRun(); return; }
    var r = new PadRuntime();
    r.All.Add(new CMode { Name = "rush", Title0 = "KAIJU \"RUSH\"" });
    r.All.Add(new CMode { Name = "hold", Title0 = "HOLD", Challenge = true });
    r.All.Add(new CMode { Name = "PLAIN", Title0 = "", AtShot = true });
    Feed.Make(a[0]); PadChat.Make();
    foreach (var step in a.Skip(1)) {
      int ms;
      if (int.TryParse(step, out ms)) { for (int t = 0; t < ms; t += 5) { Feed.On.Poll(); if (PadChat.On != null) PadChat.On.Tick(r); System.Threading.Thread.Sleep(5); } continue; }
      Console.WriteLine("STEP " + step);
      switch (step) {
        case "game": Feed.On.GameStart(); break;
        case "ball": r.Live = true; r.Tilted = false; Feed.On.BallStart(1, 1, null); break;
        case "endball": r.Live = false; Feed.On.BallEnd(); break;
        case "over": r.Live = false; Feed.On.GameEnd(); break;
        case "tilt": r.Live = false; r.Tilted = true; break;
        case "blocked": r.No = "cooldown"; break;
        case "free": r.No = null; break;
        case "practice": Practice.Game = 1; break;
        case "busy": r.All[0].Running = true; break;
        case "idle": foreach (var m in r.All) m.Running = false; break;
        case "shot": r.All[2].Running = true; r.All[2].Pending = null; break;
        case "poor": Glue.Points = 40; break;
        case "look": Func<string, Component> f = n => (Component)typeof(PadChat).GetField(n, BindingFlags.Instance | BindingFlags.NonPublic).GetValue(PadChat.On);
          Console.WriteLine("LOOK foot " + ((RectTransform)f("foot").gameObject.GetComponent<RectTransform>()).anchoredPosition.y + " of " + ((RectTransform)f("box")).sizeDelta.y); break;
      }
    }
  }
}
"""


@pytest.fixture(scope="module")
def exe(tmp_path_factory):
    if not shutil.which("mcs") or not shutil.which("mono"):
        pytest.skip("needs Mono's compiler (mcs) and mono")
    src = open(os.path.join(UNITY, "PadModes.cs"), encoding="utf-8-sig").read().replace("\r\n", "\n")
    feed = src[src.index("public class Feed {"):src.index("public class PlayerNames {")]
    chat = open(os.path.join(UNITY, "PadChat.cs"), encoding="utf-8-sig").read().replace("\r\n", "\n")
    for name, ms in (("PollMs", 100), ("WaitMs", 900), ("TryMs", 50), ("LastMs", 700)):
        chat, n = re.subn(r"\b%s = \d+" % name, "%s = %d" % (name, ms), chat)
        assert n == 1, name
    d = tmp_path_factory.mktemp("chat")
    # the stand-ins shadow nothing of Unity's: Panel and the rest are the runtime's own names
    (d / "t.cs").write_text(STAND_IN + feed.replace("ScoreGapMs = 1000", "ScoreGapMs = 100").replace("LiveHoldMs = 5000", "LiveHoldMs = 100"), encoding="utf-8")
    (d / "chat.cs").write_text(chat, encoding="utf-8")
    got = subprocess.run(["mcs", "-nologo", "-out:" + str(d / "t.exe"), str(d / "t.cs"), str(d / "chat.cs")], capture_output=True, text=True)
    assert got.returncode == 0, got.stdout + got.stderr
    return str(d / "t.exe")


class App:
    """The app: votes on or not, and one vote's winner."""

    def __init__(self, chat=1, do=None, state="won"):
        self.chat, self.do, self.state, self.events, self.asked, self.heads, self.heard = chat, do, state, [], [], [], 0
        app = self

        class H(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                doc = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                if self.path == "/chat":
                    app.asked.append(doc)
                    out = app.answer(doc)
                else:
                    app.events.append(doc)
                    app.heads.append((self.headers.get("X-PAD-Chat"), "event" in doc))
                    out = {"rev": 0, "names": [], "chat": 1} if app.chat else {}
                body = json.dumps(out).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass
        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def answer(self, doc):
        if self.state == "off":
            return {"id": 0, "state": "off"}
        if not doc["in_play"] or not self.do:
            return {"id": 0, "state": "idle", "want": 1}
        out = {"id": 4, "state": self.state, "left": 0, "votes": 3, "opts": [["A", 2], ["B", 1]], "win": 1}
        if "done" in doc:
            self.heard += 1
        if self.heard < 3:                      # the app is slow to take it in: it is told again
            out["do"] = self.do
        return out


def run(exe, tmp_path, app, *steps, live=True):
    (tmp_path / "scorefeed.cfg").write_text("feed http://127.0.0.1:%d/scores\ntitle T\n%s" % (app.srv.server_port, "live\n" if live else ""))
    got = subprocess.run(["mono", exe, str(tmp_path), *steps], capture_output=True, encoding="utf-8", timeout=60, env=dict(os.environ, LC_ALL="C.UTF-8"))
    assert got.returncode == 0, got.stdout + got.stderr
    return got.stdout.splitlines()


def test_the_apps_own_answers_are_read(exe, tmp_path):
    ours = answers()
    first = next(a for a in ours if a["state"] == "open")
    lines = [json.dumps(a, ensure_ascii=False, separators=(",", ":")) for a in [first] + ours]
    odd = ['{"rev":3,"names":["A"],"chat":1}', '{"id":0,"state":"off"}', '{"id":1,"win":3,"state":"won","opts":[["A",1]]}',
           '{"id":1,"opts":[["A",1],["B",2],["C",3],["D",4],["E",5]]}', '{"id":-1}', '{"id":99999999999}', "[]", "{", '{"id":1}x',
           '{"id":"1"}', '{"state":3}', '{"state":null}', '{"opts":[["A"]]}', '{"opts":[[1,"A"]]}', '{"votes":1.5}']
    (tmp_path / "in.txt").write_text("\n".join(lines + odd) + "\n", encoding="utf-8", newline="\n")
    got = subprocess.run(["mono", exe, "read", str(tmp_path / "in.txt")], capture_output=True, encoding="utf-8", timeout=60, env=dict(os.environ, LC_ALL="C.UTF-8"))
    assert got.returncode == 0, got.stdout + got.stderr
    out = got.stdout.splitlines()
    assert {a["state"] for a in ours} >= {"idle", "open", "won"} and any("do" in a for a in ours)
    for a, line in zip(ours, out[1:]):
        want = [a["id"], a["state"], a.get("left", 0), a.get("votes", 0), a.get("win", 0), a.get("do", ""), a.get("want", 0), 0]
        assert line == "|".join([str(w) for w in want] + ["%s=%d" % (n, v) for n, v in a.get("opts", [])])
    rest = out[len(lines):]
    assert rest[:3] == ["0||0|0|0||0|1", "0|off|0|0|0||0|0", "1|won|0|0|0||0|0|A=1"]
    assert rest[3:len(odd)] == ["refused"] * (len(odd) - 3)
    assert rest[len(odd):] == ["fuzz True", "deep refused"]


def test_nothing_is_asked_or_drawn_without_votes(exe, tmp_path):
    app = App(chat=0, do="award points")
    out = run(exe, tmp_path, app, "game", "ball", "800", "over", "300")
    assert set(app.heads) == {("1", True), (None, False)} and not app.asked      # the game's report is no live event
    assert not [x for x in out if x.startswith(("GAME", "PANEL", "TEXT", "SENT")) or "chat:" in x]
    app = App(chat=1, do="award points")
    out = run(exe, tmp_path, app, "game", "ball", "500", live=False)
    assert not app.events and not app.asked and not [x for x in out if "chat:" in x]


def test_what_it_offers_and_a_games_course(exe, tmp_path):
    app = App()
    out = run(exe, tmp_path, app, "game", "ball", "500", "poor", "300", "busy", "300", "over", "500")
    assert "LOG chat: the app has votes on" in out
    can = app.asked[0]["can"]
    assert [d for d, _n in can] == ["award points", "award save", "award ball", "award extra", "handicap points", "handicap flippers",
                                    "handicap lights", "mode 0", "mode 2"]                       # mode 1 only plays in its own game
    assert dict(can)["mode 0"] == 'KAIJU "RUSH"' and dict(can)["mode 2"] == "PLAIN"
    assert app.asked[0]["game"] == "T" and app.asked[0]["in_play"] == 1 and "zero" not in app.asked[0]
    assert any(a.get("zero") for a in app.asked) and app.asked[0]["busy"] == 0 and any(a["busy"] for a in app.asked)
    last = [a for a in app.asked if a.get("over")]
    assert len(last) == 1 and app.asked[-1] is last[0] and last[0]["in_play"] == 0 and "can" not in last[0]


def test_a_practice_game_has_no_votes(exe, tmp_path):
    app = App(do="award points")
    out = run(exe, tmp_path, app, "practice", "game", "ball", "500")
    assert not app.asked and not [x for x in out if x.startswith("GAME")]


@pytest.mark.parametrize("do, did", [("award points", "points 500000"), ("handicap points", "points -500000"), ("award save", "save 15"),
                                     ("award ball", "ball 1"), ("award extra", "extra")])
def test_a_win_is_done_once_and_told_until_heard(exe, tmp_path, do, did):
    app = App(do=do)
    out = run(exe, tmp_path, app, "game", "ball", "1200")
    assert [x for x in out if x.startswith("GAME")] == ["GAME " + did]
    assert [a["done"] for a in app.asked if "done" in a][:3] == [{"id": 4, "ok": 1, "why": ""}] * 3
    assert "done" not in app.asked[-1]
    assert "PANEL up" not in out and "TEXT winner A" in out and "TEXT tally 2 OF 3 VOTES" in out     # made up already
    if do == "handicap points":
        assert app.events[-1]["scores"] == [4500000]             # the feed's score goes down too


def test_a_win_waits_for_its_turn_and_then_says_why(exe, tmp_path):
    app = App(do="award points")
    out = run(exe, tmp_path, app, "game", "ball", "tilt", "1600")
    assert not [x for x in out if x.startswith("GAME")]
    assert "TEXT tally NOT THIS TIME" in out
    assert next(a["done"] for a in app.asked if "done" in a) == {"id": 4, "ok": 0, "why": "the ball was tilted"}
    app = App(do="award points")
    out = run(exe, tmp_path, app, "game", "endball", "300", "ball", "400")
    assert out.index("GAME points 500000") > out.index("STEP ball")


def test_a_mode_obeys_the_gates(exe, tmp_path):
    out = run(exe, tmp_path, App(do="mode 0"), "game", "ball", "500")
    assert out.count("START rush") == 1 and "LOG chat: the vote's mode started" in out
    out = run(exe, tmp_path, App(do="mode 0"), "blocked", "game", "ball", "400", "free", "400")
    assert out.index("START rush") > out.index("STEP free")
    app = App(do="mode 0")
    out = run(exe, tmp_path, app, "busy", "game", "ball", "1500")
    assert "START rush" not in out
    assert next(a["done"] for a in app.asked if "done" in a) == {"id": 4, "ok": 0, "why": "another mode was still running"}
    out = run(exe, tmp_path, App(do="mode 2"), "game", "ball", "400", "shot", "400")       # it waits for a ball on its shot
    assert out.count("START PLAIN") == 1 and out.index("LOG chat: the vote's mode started") > out.index("STEP shot")
    app = App(do="mode 2")
    run(exe, tmp_path, app, "game", "ball", "1500")
    assert next(a["done"] for a in app.asked if "done" in a)["ok"] == 0


@pytest.mark.parametrize("do, on, off", [("handicap lights", "dark True", "dark False"), ("handicap flippers", "cross True True", "cross False")])
def test_a_handicap_is_taken_back(exe, tmp_path, do, on, off):
    def calls(*steps):
        out = run(exe, tmp_path, App(do=do), "game", "ball", *steps)
        return out, [x[5:] for x in out if x.startswith("GAME")]
    out, got = calls("1500")
    assert got[0] == on and got[1].startswith(off) and len(got) == 2
    for end in ("endball", "over", "tilt"):
        out, got = calls("400", end, "200")
        assert len(got) == 2 and got[1].startswith(off) and [x for x in out if x.startswith("GAME")][1] in out[out.index("STEP " + end):]


def test_the_panel_fits_each_votes_choices(exe, tmp_path):
    class Two(App):
        def answer(self, doc):
            n = 2 if len(self.asked) > 5 else 4
            return {"id": 9 - n, "state": "open", "left": 9000, "votes": 0, "opts": [["C%d" % i, 0] for i in range(n)]}
    out = run(exe, tmp_path, Two(), "game", "ball", "350", "look", "1500", "look")
    assert [x for x in out if x.startswith("LOOK")] == ["LOOK foot -284 of 322", "LOOK foot -172 of 210"]


def test_votes_off_or_the_app_gone(exe, tmp_path):
    app = App(state="off")
    app.do = "award points"
    app.chat = 1
    out = run(exe, tmp_path, app, "game", "ball", "400")
    assert "LOG chat: votes are off" in out and not [x for x in out if x.startswith("GAME")]
    app = App(do="award points", state="open")

    def closing():
        while len(app.asked) < 3:
            threading.Event().wait(0.01)
        app.srv.shutdown()
        app.srv.server_close()
    threading.Thread(target=closing, daemon=True).start()
    out = run(exe, tmp_path, app, "game", "ball", "4000")
    assert sum("chat: the app is not there" in x for x in out) == 1 and out[-1] != "" and "PANEL down" in out


def test_the_lamps_go_dark_and_come_back(exe, tmp_path):
    (tmp_path / "lamps.txt").write_text("\n".join([
        "62 171 5 9 9 9", "62 198 7 2 1 2 3", "62 182 5 4 4 4", "62 132 3 40",                         # two alone, two at once, a coil
        "60 48 139 9 1 2 3 2", "60 62 251 0 8 8 8", "60 11 131 3",                                      # the Pinotaur's: a run, a show, the GI
        "dark", "62 171 5 1 1 1", "62 133 3", "60 62 251 0 7 7 7", "back", "62 171 6 1 1 1", "lost", "dark"]) + "\n")
    got = subprocess.run(["mono", exe, "lamps", str(tmp_path)], capture_output=True, encoding="utf-8", timeout=60)
    assert got.returncode == 0, got.stdout + got.stderr
    out = got.stdout.splitlines()
    assert out[:3] == ["False", "LOG chat: the lamps are followed at Board.send", "False"]
    sent = [x[5:] for x in out[3:] if x.startswith("SENT ")]
    assert sent[:7] == ["62 171 5 9 9 9", "62 198 7 2 1 2 3", "62 182 5 4 4 4", "62 132 3 40", "60 48 139 9 1 2 3 2", "60 62 251 0 8 8 8", "60 11 131 3"]
    dark = sent[7:sent.index("62 133 3")]
    assert set(dark) == {"62 171 5 0 0 0", "62 171 7 0 0 0", "62 171 8 0 0 0", "62 173 5 0 0 0", "60 48 139 9 0 0 0 1", "60 48 139 10 0 0 0 1",
                         "60 62 251 0 0 0 0", "60 12 131 3", "60 11 131 3"}                              # the last: the look whether it is there
    at = sent.index("62 133 3")
    assert sent[at + 1] == "60 62 251 0 0 0 0"                                                          # a frame of the show, black
    assert sent[at + 2:at + 9] == ["62 198 7 2 1 2 3", "62 182 5 4 4 4", "60 48 139 9 1 2 3 2", "60 11 131 3", "62 171 5 1 1 1",
                                   "60 62 251 0 7 7 7", "62 171 6 1 1 1"]
    assert "62 171 6 0 0 0" in sent[at + 9:]                                                            # its hook was taken out: put in again


def test_it_is_built_and_every_glue_has_what_it_calls():
    assert '"$HERE/PadChat.cs"' in open(os.path.join(UNITY, "build.sh"), encoding="utf-8").read()
    chat = open(os.path.join(UNITY, "PadChat.cs"), encoding="utf-8").read()
    for name in sorted(set(re.findall(r"Glue\.(Chat\w+)", chat))):
        for g in ("pc", "scooby", "bj", "ed"):
            assert re.search(r"public static \S+ %s\(" % name, open(os.path.join(UNITY, "glue_%s.cs" % g), encoding="utf-8").read()), (g, name)
