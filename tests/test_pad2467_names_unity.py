"""PAD-2467: the players' names on Spooky's Unity games: PadModes.cs's Feed and PlayerNames compiled with Mono against a
stand-in for the few Unity classes they use, and run against a server that answers as the app does."""
import os
import re
import shutil
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_pad2467_names_proc import _App  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CS = os.path.join(ROOT, "tools", "spooky_emu", "modes", "unity", "PadModes.cs")

STAND_IN = r"""
using System; using System.Collections.Generic; using System.Globalization; using System.IO; using System.Linq;
using System.Text; using UnityEngine; using UnityEngine.UI;
namespace UnityEngine {
  public class Object { public static void DontDestroyOnLoad(object o) {} public static void Destroy(object o) {} }
  public struct Vector2 { public float x, y; public Vector2(float a, float b) { x = a; y = b; } public static Vector2 zero; }
  public struct Color {}
  public static class Mathf {
    public static float Min(float a, float b) { return Math.Min(a, b); }
    public static float Clamp01(float v) { return Math.Max(0, Math.Min(1, v)); } }
  public class Component : Object { public GameObject gameObject; public Transform transform { get { return gameObject.transform; } }
    public T GetComponent<T>() where T : Component, new() { return gameObject.GetComponent<T>(); } }
  public class Transform { public Transform parent; public GameObject gameObject; public void SetParent(Transform t, bool b) { parent = t; } }
  public class GameObject : Object { public string name; public bool on = true; public Transform transform = new Transform();
    readonly List<Component> all = new List<Component>();
    public GameObject(string n) { name = n; transform.gameObject = this; }
    public T AddComponent<T>() where T : Component, new() { var c = new T { gameObject = this }; all.Add(c); return c; }
    public T GetComponent<T>() where T : Component, new() { return all.OfType<T>().FirstOrDefault() ?? AddComponent<T>(); }
    public void SetActive(bool v) { on = v; if (name == "box") Console.WriteLine(v ? "UP" : "DOWN"); } }
  public class RectTransform : Component { public Vector2 anchorMin, anchorMax, offsetMin, offsetMax; }
  public enum RenderMode { ScreenSpaceOverlay }
  public class Canvas : Component { public RenderMode renderMode; public int sortingOrder; }
  public class CanvasGroup : Component { public float alpha; }
  public class AudioClip : Object { public int n, rate; public static AudioClip Create(string s, int n, int ch, int rate, bool st) { return new AudioClip { n = n, rate = rate }; }
    public bool SetData(float[] d, int at) { return true; } }
  public class AudioSource : Component { public bool playOnAwake; public float spatialBlend, volume; public object outputAudioMixerGroup; public AudioClip clip;
    public void Play() { Console.WriteLine("VOICE " + clip.n + " " + clip.rate); } }
}
namespace UnityEngine.UI {
  public class CanvasScaler : Component { public enum ScaleMode { ScaleWithScreenSize } public ScaleMode uiScaleMode; public Vector2 referenceResolution; }
  public class Image : Component { public Color color; }
}
namespace TMPro {
  public enum TextAlignmentOptions { Center }
  public class TMP_FontAsset { public bool HasCharacters(string s) { return s.All(c => c < 128); } }
  public class TextMeshProUGUI : Component { public TextAlignmentOptions alignment; public bool enableAutoSizing, enableWordWrapping;
    public float fontSizeMin, fontSizeMax; public Color color; public TMP_FontAsset font; string t;
    public string text { get { return t; } set { t = value; Console.WriteLine("TEXT " + value); } } }
}
public static class Loader { public static void Log(string s) { Console.WriteLine("LOG " + s); } }
public static class Panel { public static Color Colour(string s) { return new Color(); } }
public static class Port { static TMPro.TMP_FontAsset f = new TMPro.TMP_FontAsset(); public static TMPro.TMP_FontAsset Font(string s) { return f; } }
public static class PadAccess { public static bool Speaking; }
public static class PadLevels { public static int CpGame; public static bool HcOn; public static string Signed(int v) { return v.ToString("+0;-0;0"); } }
public static class Practice { public static object Game; }
public class CMode { public string Name; public int RunPlayer; public long Total; }
public static class Coop { public static int Game; public static bool CountNameOk(string s) { return true; } }
public static class Glue { public static int P; public static bool HasPlayers() { return true; } public static int Player() { return P; }
  public static int NumPlayers() { return P + 1; }
  public static long PlayerScore() { return 100 * (P + 1); } public static AudioSource VoiceChannel() { return null; } }
public static class Program {
  static void Wait(int ms) { for (int t = 0; t < ms; t += 10) { Feed.On.Poll(); PlayerNames.On.Tick(); System.Threading.Thread.Sleep(10); } }
  public static void Main(string[] a) {
    if (a[0] == "read") {
      foreach (var f in a.Skip(1)) { var g = PlayerNames.Read(File.ReadAllBytes(f));
        Console.WriteLine(g == null ? "none" : g.Rev + "|" + string.Join("|", g.Typed) + "|" + string.Join("|", g.Plain) + "|" + g.Voice); }
      return;
    }
    Feed.Make(a[0]);
    Feed.On.GameStart();
    foreach (var c in a[1]) {
      int p = c - '0';
      Console.WriteLine("TURN " + p);
      Glue.P = p - 1; Feed.On.BallStart(p, 1, null); Wait(int.Parse(a[2])); Feed.On.BallEnd();
    }
    Feed.On.GameEnd(); Wait(1500);
  }
}
"""


@pytest.fixture(scope="module")
def exe(tmp_path_factory):
    if not shutil.which("mcs") or not shutil.which("mono"):
        pytest.skip("needs Mono's compiler (mcs) and mono")
    src = open(CS, encoding="utf-8-sig").read().replace("\r\n", "\n")
    feed = src[src.index("public class Feed {"):src.index("// ------------------------------------------------------------------ mode boards")]
    d = tmp_path_factory.mktemp("cs")
    (d / "t.cs").write_text(STAND_IN + re.sub(r"BannerMs = \d+", "BannerMs = 600", feed), encoding="utf-8")
    got = subprocess.run(["mcs", "-nologo", "-out:" + str(d / "t.exe"), str(d / "t.cs")], capture_output=True, text=True)
    assert got.returncode == 0, got.stdout + got.stderr
    return str(d / "t.exe")


def _run(exe, *args):
    got = subprocess.run(["mono", exe, *args], capture_output=True, encoding="utf-8", timeout=60,
                         env=dict(os.environ, LC_ALL="C.UTF-8"))
    assert got.returncode == 0, got.stdout + got.stderr
    return got.stdout.splitlines()


def _cfg(d, port):
    (d / "scorefeed.cfg").write_text("feed http://127.0.0.1:%d/scores\nlive\n" % port)
    return str(d)


def _turns(lines):
    out = []
    for line in lines:
        if line.startswith("TURN"):
            out.append([])
        elif out and line.startswith(("TEXT", "VOICE")):
            out[-1].append(line)
    return out


def test_each_turn_shows_and_speaks_the_right_name(exe, tmp_path):
    app = _App(["Ann", "Bob", "Zoë", ""])
    turns = _turns(_run(exe, _cfg(tmp_path, app.srv.server_port), "112341", "900"))

    def shown(p, name):
        return ["TEXT PLAYER %d" % p, "TEXT <noparse>%s</noparse>" % name]
    voice = ["VOICE 2205 22050"]
    assert turns == [shown(1, "Ann") + voice, [], shown(2, "Bob"), shown(3, "Zoe") + voice, [], shown(1, "Ann") + voice]
    assert app.gets == ["/names/voice/9/1", "/names/voice/9/2", "/names/voice/9/3"]
    report = [b for _h, b in app.posts if "event" not in b]
    assert len(report) == 1 and report[0]["names"] == ["Ann", "Bob", "Zoë", ""]
    assert [h for h, b in app.posts if "event" not in b] == [None]
    assert {h for h, b in app.posts if "event" in b} == {"1"}
    assert "names" not in app.posts[0][1] and app.posts[3][1]["names"] == ["Ann"]


def test_no_names_or_no_app_shows_nothing(exe, tmp_path):
    app = _App([])
    lines = _run(exe, _cfg(tmp_path, app.srv.server_port), "12", "500")
    assert _turns(lines) == [[], []] and all("names" not in b for _h, b in app.posts)
    app.srv.shutdown()
    app.srv.server_close()
    assert _turns(_run(exe, _cfg(tmp_path, app.srv.server_port), "12", "500")) == [[], []]


def test_an_answer_that_is_none_is_no_names(exe, tmp_path):
    good = '{"rev": 7, "names": ["A\\"b, \\u00e9", "", "x"], "show": ["Ab", "", "x"], "voice": "/names/voice/7/"}'
    cases = [good, '{"rev":7,"names":["A"],"voice":"http://1.2.3.4/names/voice/1/"}', '{"rev":7,"names":["A"],"voice":"/names/voice/../1/"}',
             "", "{", "[]", '{"rev":1}', '{"rev":0,"names":["A"]}', '{"rev":1,"names":[""]}', '{"rev":1,"names":"A"}',
             '{"rev":"x","names":["A"]}', '{"rev":1,"names":[3]}', '{"rev":1,"names":[]}']
    files = []
    for i, c in enumerate(cases):
        (tmp_path / str(i)).write_text(c, encoding="utf-8")
        files.append(str(tmp_path / str(i)))
    (tmp_path / "bad").write_bytes(b'{"rev":1,"names":["\xff"]}')
    out = _run(exe, "read", *files, str(tmp_path / "bad"))
    assert out[:3] == ['7|A"b, é||x|Ab||x|/names/voice/7/', "7|A|A|", "7|A|A|"]
    assert out[3:] == ["none"] * (len(cases) - 2)
