// PadAccess.cs - PAD-2138: accessibility on Spooky's Unity titles, from the mode file format (tools/jjp_emu/MODES.md).
//
// title.cfg colour_blind = off|red_green|blue_yellow puts a Color Blind row on the settings page (the title's choice
// by default) and spoken_scores = on a Spoken Scores row (Off by default); both are saved in pad_settings.cfg.  The
// glue detours the game's lowest LED colour writes (Glue.AccessHook) so every colour it sends to the board, its
// shows' and ours, is remapped here; where it cannot, ours are remapped (Ours).  The remap and the words are
// core/accessibility.py's (tests/test_pad2138_accessibility.py holds the two to the same numbers); the words are the
// speak_NN_<word>.wav files the build puts in modes/speak.
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Text;
using System.Threading;
using UnityEngine;

namespace PadModes {

public static class PadAccess {
    public static readonly string[] CvdKeys = { "off", "red_green", "blue_yellow" };
    public static readonly string[] CvdNames = { "Off", "Red-Green", "Blue-Yellow" };
    public const string CvdRow = "Color Blind";
    public const string SpRow = "Spoken Scores";
    static readonly int[][,] Map = {
        new int[,] { { 0, -50 }, { 250, 1050 }, { 500, 1550 }, { 1200, 1900 }, { 1800, 2100 }, { 2400, 2600 },
                     { 2750, 3350 }, { 3000, 3400 }, { 3600, 3550 } },
        new int[,] { { 0, 0 }, { 250, 250 }, { 500, 400 }, { 1200, 1350 }, { 1800, 2000 }, { 2400, 2300 },
                     { 2750, 2900 }, { 3000, 3050 }, { 3600, 3600 } } };
    public static readonly string[] Words = { "zero", "one", "two", "three", "four", "five", "six", "seven", "eight",
        "nine", "ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen",
        "nineteen", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety", "hundred", "thousand",
        "million", "billion", "player", "points" };
    const float Hold = 2f, Gap = 0.04f, Again = 30f;

    public static bool CvdOn, SpOn;
    public static int Cvd, Sp;
    public static bool Any { get { return CvdOn || SpOn; } }
    // the glue's detours are in: the game's colours (and ours, which go through them) are remapped there
    public static volatile bool Hooked;
    static int count, saidN = -1, saidP = -1, shown;
    static float saidAt = -100f;
    static string dir;
    static readonly long[] scores = new long[4];
    static int endP = -1;
    static long endS;
    static int lastP = -1;
    static long lastS;
    static float lastAt;
    static readonly Queue<int> q = new Queue<int>();
    static int qn;
    static float busyTo;
    static bool holding, holdSaid;
    static float holdT0;
    static AudioSource src;

    static int Posmod(int x, int m) { int r = x % m; return r < 0 ? r + m : r; }

    // rgb (0xRRGGBB) as colour-blind preset 1 (red-green) or 2 (blue-yellow) shows it
    public static int Remap(int rgb, int preset) {
        if (preset != 1 && preset != 2) return rgb & 0xffffff;
        int r = (rgb >> 16) & 255, g = (rgb >> 8) & 255, b = rgb & 255;
        int mx = Math.Max(r, Math.Max(g, b)), mn = Math.Min(r, Math.Min(g, b)), d = mx - mn;
        if (d == 0) return rgb & 0xffffff;
        int h = mx == r ? 600 * (g - b) / d : mx == g ? 600 * (b - r) / d + 1200 : 600 * (r - g) / d + 2400;
        h = Posmod(h, 3600);
        var pts = Map[preset - 1];
        int o = h;
        for (int k = 0; k < pts.GetLength(0) - 1; k++) {
            int a = pts[k, 0], oa = pts[k, 1], bb = pts[k + 1, 0], ob = pts[k + 1, 1];
            if (a <= h && h < bb) {
                int dd = Posmod(ob - oa, 3600);
                if (dd > 1800) dd -= 3600;
                o = oa + dd * (h - a) / (bb - a);
                break;
            }
        }
        o = Posmod(o, 3600);
        int sector = o / 600, f = o % 600, rise = mn + d * f / 600, fall = mx - d * f / 600;
        int[] c;
        switch (sector) {
            case 0: c = new[] { mx, rise, mn }; break;
            case 1: c = new[] { fall, mx, mn }; break;
            case 2: c = new[] { mn, mx, rise }; break;
            case 3: c = new[] { mn, fall, mx }; break;
            case 4: c = new[] { rise, mn, mx }; break;
            default: c = new[] { mx, mn, fall }; break;
        }
        return (c[0] << 16) | (c[1] << 8) | c[2];
    }

    static List<int> BelowThousand(long n) {
        var o = new List<int>();
        if (n >= 100) { o.Add((int)(n / 100)); o.Add(28); n %= 100; }
        if (n >= 20) { o.Add(20 + (int)(n / 10) - 2); n %= 10; }
        if (n > 0) o.Add((int)n);
        return o;
    }

    // the word numbers (into Words) that say n
    public static List<int> Number(long n) {
        if (n <= 0) return new List<int> { 0 };
        var o = new List<int>();
        long[] at = { 1000000000L, 1000000L, 1000L };
        int[] word = { 31, 30, 29 };
        for (int i = 0; i < 3; i++) {
            if (n < at[i]) continue;
            long hi = n / at[i];
            o.AddRange(hi < 1000 ? BelowThousand(hi % 1000) : Number(hi));
            o.Add(word[i]);
            n %= at[i];
        }
        o.AddRange(BelowThousand(n));
        return o;
    }

    public static string WordPath(int i) { return Path.Combine(Path.Combine(dir ?? ".", "speak"), string.Format("speak_{0:00}_{1}.wav", i, Words[i])); }

    // title.cfg `lamp_colours = red ff8800, blue 00ff40` (PAD-2635): the game's nine colours as the project shows them,
    // no row.  It waits while a colour-blind preset is on, and a lamp one of our modes or shows lights keeps their colour.
    public static readonly string[] LcNames = { "red", "orange", "yellow", "green", "cyan", "blue", "purple", "magenta", "white" };
    public static readonly int[] LcGame = { 0xff0000, 0xff6000, 0xffd000, 0x00ff00, 0x00ffff, 0x0000ff, 0x8000ff, 0xff00ff, 0xffffff };
    static readonly int[] LcHues = { 0, 225, 489, 1200, 1800, 2400, 2701, 3000, 3600 };
    public static int[] Lc;                                 // the nine colours, or null: the game's own
    static readonly bool[] held = new bool[1024];           // LEDs we hold, where the game sends them later (Beetlejuice)
    [ThreadStatic] static int ourWrite;
    static int kept;

    // whether a colour on its way out may change
    public static bool On { get { return Cvd != 0 || Lc != null; } }

    // the nine colours title.cfg's lamp_colours asks for, or null (off, nothing changed, not readable)
    public static int[] LcParse(string value) {
        var to = (int[])LcGame.Clone();
        foreach (var part in (value ?? "").Split(',')) {
            var w = part.Trim().ToLowerInvariant().Split(new[] { ' ', '\t' }, StringSplitOptions.RemoveEmptyEntries);
            if (w.Length == 0 || (w.Length == 1 && (w[0] == "on" || w[0] == "yes"))) continue;
            int i = Array.IndexOf(LcNames, w[0]), c;
            if (w.Length != 2 || i < 0 || !int.TryParse(w[1].TrimStart('#'), System.Globalization.NumberStyles.HexNumber,
                    System.Globalization.CultureInfo.InvariantCulture, out c)) return null;
            to[i] = c & 0xffffff;
        }
        return to.SequenceEqual(LcGame) ? null : to;
    }

    // rgb (0xRRGGBB) with the nine colours changed to `to`; core/lamp_colours.py remap_to
    public static int LcRemap(int rgb, int[] to) {
        int r = (rgb >> 16) & 255, g = (rgb >> 8) & 255, b = rgb & 255;
        int mx = Math.Max(r, Math.Max(g, b)), mn = Math.Min(r, Math.Min(g, b)), d = mx - mn, h = 0;
        if (d != 0) {
            h = mx == r ? 600 * (g - b) / d : mx == g ? 600 * (b - r) / d + 1200 : 600 * (r - g) / d + 2400;
            h = ((h % 3600) + 3600) % 3600;
        }
        int i = 0, o = 0;
        while (i < 7 && h >= LcHues[i + 1]) i++;
        int j = (i + 1) % 8;
        for (int sh = 16; sh >= 0; sh -= 8) {
            int di = ((to[i] >> sh) & 255) - ((LcGame[i] >> sh) & 255), dj = ((to[j] >> sh) & 255) - ((LcGame[j] >> sh) & 255),
                dw = ((to[8] >> sh) & 255) - ((LcGame[8] >> sh) & 255);
            int a = di + (dj - di) * (h - LcHues[i]) / (LcHues[i + 1] - LcHues[i]);
            o |= Math.Max(0, Math.Min(255, ((rgb >> sh) & 255) + (d * a + mn * dw) / 255)) << sh;
        }
        return o;
    }

    // a lamp of the game's in a colour of ours (a mode's, a block's, a light show's)
    public static bool Light(string lamp, Color32 c) {
        ourWrite++;
        try { return Glue.LampSet(lamp, Ours(lamp, c)); } finally { ourWrite--; }
    }
    public static void Own(int led, bool on) { if (led >= 0 && led < held.Length) held[led] = on; }
    public static bool Held(int led) { return led >= 0 && led < held.Length && held[led]; }

    // a colour on its way to the board, as the operator's Color Blind row or the project's lamp colours show it (the
    // glue's detours; any thread)
    public static void Colour(object led, ref byte r, ref byte g, ref byte b) { Colour(led, false, ref r, ref g, ref b); }
    public static void Colour(object led, bool ours, ref byte r, ref byte g, ref byte b) {
        int p = Cvd;
        var to = Lc;
        if (inGame > 0 || (p == 0 && to == null)) return;
        int v = (r << 16) | (g << 8) | b;
        if (p == 0 && (ours || ourWrite > 0)) {
            if (kept < 4 && v != 0 && Interlocked.Increment(ref kept) <= 4)
                Loader.Log(string.Format("lamp colours: led {0} keeps our own {1:x6}", led, v));
            return;
        }
        int o = p != 0 ? Remap(v, p) : LcRemap(v, to);
        if (o == v) return;
        r = (byte)(o >> 16); g = (byte)(o >> 8); b = (byte)o;
        Interlocked.Increment(ref count);
        if (shown < 8 && Interlocked.Increment(ref shown) <= 8)
            Loader.Log(string.Format("{3}: led {0} shown {1:x6} for the game's {2:x6}", led, o, v,
                p != 0 ? "colour-blind inserts" : "lamp colours"));
    }

    public static Color32 Colour(string led, Color32 c) {
        byte r = c.r, g = c.g, b = c.b;
        Colour(led, ref r, ref g, ref b);
        return new Color32(r, g, b, c.a);
    }

    // a colour of ours: remapped here only when the game's writes are not
    public static Color32 Ours(string led, Color32 c) { return Hooked || Cvd == 0 ? c : Colour(led, c); }

    // a game LED method of the glue's, run as it was with its colour already remapped; one it calls in turn is left alone
    [ThreadStatic] static int inGame;
    public static void Pass(Detour d, Action a) { inGame++; try { d.Call(a); } finally { inGame--; } }

    // one of the game's LED methods sent to the glue's static method `ours` (an instance method: the instance first)
    public static Detour Hook(Type t, string name, Type[] args, string ours, List<string> got) {
        const BindingFlags all = BindingFlags.Static | BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic;
        var mi = t.GetMethod(name, all, null, args, null);
        var to = typeof(Glue).GetMethod(ours, BindingFlags.Static | BindingFlags.Public | BindingFlags.NonPublic);
        if (mi == null || to == null) {
            Loader.Log("colour-blind inserts: " + t.Name + "." + name + (mi == null ? " is not in this game" : " has no glue"));
            return null;
        }
        var d = new Detour(mi, to);
        got.Add(d.Name);
        return d;
    }

    // what AccessHook says: the methods detoured, or null when none were
    public static string Got(List<string> got) { return got.Count == 0 ? null : string.Join(", ", got.ToArray()); }

    // title.cfg's two keys, then the operator's saved rows (PadLevels.Load)
    public static void Load(Dictionary<string, string> title, string modeDir) {
        dir = modeDir;
        string k = PadRuntime.Get(title, "colour_blind", "off").Trim().ToLowerInvariant();
        Cvd = Math.Max(0, Array.IndexOf(CvdKeys, k));
        CvdOn = Cvd != 0;
        Lc = LcParse(PadRuntime.Get(title, "lamp_colours", ""));
        string s = PadRuntime.Get(title, "spoken_scores", "off").Trim().ToLowerInvariant();
        SpOn = s == "on" || s == "yes" || s == "1";
        Sp = 0;
    }

    public static void Saved(Dictionary<string, string> got) {
        string s;
        if (CvdOn && got.TryGetValue("colour_blind", out s) && Array.IndexOf(CvdKeys, s.Trim()) >= 0)
            Cvd = Array.IndexOf(CvdKeys, s.Trim());
        if (SpOn && got.TryGetValue("spoken_scores", out s) && s.Trim().Length > 0)
            Sp = s.Trim().ToLowerInvariant() == "on" ? 1 : 0;
    }

    public static void Told() {
        if (CvdOn) Loader.Log("colour-blind inserts: " + CvdNames[Cvd] + " on the settings page");
        if (SpOn) {
            int n = Enumerable.Range(0, Words.Length).Count(i => File.Exists(WordPath(i)));
            Loader.Log("spoken scores: " + (Sp == 1 ? "On" : "Off") + " on the settings page; " + n + " of " + Words.Length +
                " words in " + Path.Combine(dir ?? ".", "speak"));
        }
    }

    public static string Now() {
        return (CvdOn ? ", color blind " + CvdNames[Cvd] : "") + (SpOn ? ", spoken scores " + (Sp == 1 ? "On" : "Off") : "");
    }

    public static void SaveLines(StringBuilder sb) {
        if (CvdOn) sb.Append("colour_blind = " + CvdKeys[Cvd] + "\n");
        if (SpOn) sb.Append("spoken_scores = " + (Sp == 1 ? "on" : "off") + "\n");
    }

    public static void AddRows(List<PadLevels.Row> rows) {
        if (CvdOn) rows.Add(new PadLevels.Row { Label = CvdRow, Values = (string[])CvdNames.Clone(), At = Cvd, Put = i => Cvd = i });
        if (SpOn) rows.Add(new PadLevels.Row { Label = SpRow, Values = new[] { "Off", "On" }, At = Sp, Put = i => Sp = i });
    }

    // the runtime has joined: the game's colour writes detoured (the glue says which, or why not)
    public static void Ready() {
        Told();
        if (Lc != null) Loader.Log("lamp colours: " + string.Join(", ", Enumerable.Range(0, 9).Where(i => Lc[i] != LcGame[i])
            .Select(i => LcNames[i] + " " + Lc[i].ToString("x6")).ToArray()));
        if (!CvdOn && Lc == null) return;
        string got, what = CvdOn ? "colour-blind inserts" : "lamp colours";
        try { got = Glue.AccessHook(); } catch (Exception e) { got = null; Loader.Log(what + ": the game's LED writes cannot be detoured (" + e.Message + "); only ours are remapped"); }
        if (got != null) { Hooked = true; Loader.Log(what + ": " + got + " remapped"); }
    }

    public static void BallStart(int player, int ball) {
        if (ball <= 1 && player == 0) Array.Clear(scores, 0, 4);
    }

    // OnBallEnd, before the modes stop
    public static void BallEnd(int player, long score) {
        if (!SpOn) return;
        if (player >= 0 && player < 4) scores[player] = score;
        endP = player + 1; endS = score;
    }

    public static bool Speaking { get { return q.Count > 0 || PadTime.Now < busyTo; } }      // PAD-2467

    static void Say(int p0, int p1, string why) {
        if (q.Count > 0) return;
        var w = new List<int>();
        for (int p = p0; p <= p1; p++) {
            long s = p - 1 < 4 ? scores[p - 1] : 0;
            if (p0 != p1 && s == 0) continue;
            w.Add(32); w.Add(p); w.AddRange(Number(s));
        }
        if (w.Count == 0 && p0 != p1) w = new List<int> { 32, 1, 0 };
        Loader.Log("spoken scores: " + why + " - says \"" + string.Join(" ", w.Select(i => Words[i]).ToArray()) + "\"");
        foreach (int i in w) q.Enqueue(i);
        qn = w.Count; busyTo = 0f;
    }

    // once a frame
    public static void Tick(PadRuntime r) {
        float now = PadTime.Now;
        int c = count;
        if (CvdOn && c != saidN && (Cvd != saidP || now - saidAt >= 10f)) {
            saidN = c; saidP = Cvd; saidAt = now;
            Loader.Log("colour-blind inserts: " + CvdNames[Cvd] + ", " + c + " colours shown remapped");
        }
        if (!SpOn) return;
        bool on = Sp == 1;
        int ep = endP;
        endP = -1;
        if (ep > 0 && on) {
            if (lastP == ep && lastS == endS && now - lastAt < Again)
                Loader.Log("spoken scores: player " + ep + "'s ball ended again at the same score - said once");
            else {
                lastP = ep; lastS = endS; lastAt = now;
                Say(ep, ep, "the ball ended");
            }
        }
        bool held = on && PadPage.IsReady && Glue.SwitchHeld(PadPage.LeftSw) && !Glue.SwitchHeld(PadPage.RightSw) &&
                    !PadPage.IsOpen && !Practice.IsOpen && PadRuntime.Attract;
        if (!held) { holding = false; holdSaid = false; }
        else if (!holding) { holding = true; holdT0 = now; }
        else if (!holdSaid && now - holdT0 >= Hold) { holdSaid = true; Say(1, 4, "the left flipper button held in attract"); }
        if (q.Count > 0 && now >= busyTo) {
            busyTo = now + 10f;                      // until the word has loaded
            int i = q.Peek();
            string path = WordPath(i);
            Files.Clip(r, path, got => {
                if (q.Count == 0) return;
                q.Dequeue();
                if (got == null) { Loader.Log("spoken scores: " + Path.GetFileName(path) + " did not load"); q.Clear(); return; }
                if (src == null) {
                    var root = new GameObject("PadAccess");
                    UnityEngine.Object.DontDestroyOnLoad(root);
                    src = root.AddComponent<AudioSource>();
                    src.playOnAwake = false; src.spatialBlend = 0f;
                }
                AudioSource vc = null;
                try { vc = Glue.VoiceChannel(); } catch (Exception) { }
                if (vc != null) { src.outputAudioMixerGroup = vc.outputAudioMixerGroup; src.volume = Math.Max(vc.volume, 0.2f); }
                src.PlayOneShot(got);
                busyTo = PadTime.Now + got.length + Gap;
                if (q.Count == 0) Loader.Log("spoken scores: " + qn + " words played");
            });
        }
    }
}
}
