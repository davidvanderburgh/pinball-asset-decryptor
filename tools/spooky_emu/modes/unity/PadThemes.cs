// PadThemes.cs - PAD-2497: themes on Spooky's Unity titles, from the mode folder's themes.cfg (plugins/mode_themes.py
// writes it; the lines are in tools/jjp_emu/padthemes.h).  A Theme row on our settings page; theme 1 is the game as it
// was written.  Three ways in, by where the game keeps the file:
//   * a picture or clip that is a file of its own is changed as the game opens it (padunity.c, padthemes.h): this side
//     only writes which theme is on, to ~/.pad_theme;
//   * a picture inside the game's data (its key starts _extracted_assets/textures/) is a Texture2D: found by name and
//     size, and the theme's png is copied over it, so every sprite and image on it follows.  Theme 1's own is in
//     themes.cfg for those, to come back to;
//   * a clip inside the game's data (_extracted_assets/video/) is a VideoClip: the player that has it plays our file.
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;
using UnityEngine;
using UnityEngine.Experimental.Rendering;
using UnityEngine.Video;

namespace PadModes {

public static class PadThemes {
    public const string CfgName = "themes.cfg", Dir = "themes";
    const string TexKey = "_extracted_assets/textures/", VidKey = "_extracted_assets/video/";
    const float Mark = 0.0001f;        // a texture's mip bias says which theme it holds (the eye can't see it): a texture
                                       // the game unloads and loads again has its own back, and its picture with it

    class Pic { public int W, H; public readonly Dictionary<int, string> Files = new Dictionary<int, string>(); }
    static readonly List<string> names = new List<string>();
    static readonly Dictionary<int, int> music = new Dictionary<int, int>();
    static readonly Dictionary<string, List<Pic>> pics = new Dictionary<string, List<Pic>>();
    static readonly Dictionary<string, Dictionary<int, string>> clips = new Dictionary<string, Dictionary<int, string>>();
    static readonly Dictionary<string, Dictionary<int, string>> loose = new Dictionary<string, Dictionary<int, string>>();
    static readonly Dictionary<VideoPlayer, VideoClip> ours = new Dictionary<VideoPlayer, VideoClip>();
    static readonly HashSet<string> bad = new HashSet<string>();
    static VideoPlayer[] players = new VideoPlayer[0];
    static readonly Queue<KeyValuePair<Texture2D, string>> due = new Queue<KeyValuePair<Texture2D, string>>();
    static float nextScan, t0;
    static int changed;
    static bool telling;

    public static int At = 1;
    public static bool Rowed { get { return names.Count >= 2; } }

    static string StatePath { get { return Path.Combine(Environment.GetEnvironmentVariable("HOME") ?? "/tmp", ".pad_theme"); } }

    static string Stem(string key) {
        string s = Path.GetFileNameWithoutExtension(key);
        int cut = s.LastIndexOf('~');
        return cut > 0 && s.Substring(cut + 1).All(char.IsDigit) ? s.Substring(0, cut) : s;
    }

    public static void Read(string modeDir) {
        string cfg = Path.Combine(modeDir ?? ".", CfgName);
        if (names.Count > 0 || !System.IO.File.Exists(cfg)) return;
        int files = 0;
        foreach (string line in System.IO.File.ReadAllLines(cfg)) {
            var a = line.Split('\t');
            int n;
            if (line.StartsWith("#") || a.Length < 3 || !int.TryParse(a[1], out n)) continue;
            int m;
            if (a[0] == "names") names.AddRange(a[2].Split('|'));
            else if (a[0] == "music" && int.TryParse(a[2], out m)) music[n] = m;
            else if (a[0] == "dates") {                                  // PAD-2577
                int from, to;
                if (a.Length > 3 && int.TryParse(a[2], out from) && int.TryParse(a[3], out to))
                    PadCalendar.Dates.Add(new PadCalendar.Run { Theme = n, From = from, To = to });
            }
            else if ((a[0] == "picture" || a[0] == "clip") && a.Length > 3) {
                files++;
                string full = Path.Combine(Path.Combine(modeDir, Dir), a[3]), key = a[2].TrimStart('/');
                if (a[0] == "picture" && key.StartsWith(TexKey)) {
                    int w, h;
                    if (!PngSize(full, out w, out h)) { Loader.Log("themes: " + full + " is missing or not a png; left out"); continue; }
                    List<Pic> list;
                    if (!pics.TryGetValue(Stem(key), out list)) pics[Stem(key)] = list = new List<Pic>();
                    var p = list.FirstOrDefault(x => x.W == w && x.H == h);
                    if (p == null) list.Add(p = new Pic { W = w, H = h });
                    p.Files[n] = full;
                } else if (a[0] == "clip" && key.StartsWith(VidKey) && System.IO.File.Exists(full)) {
                    Dictionary<int, string> by;
                    if (!clips.TryGetValue(Stem(key), out by)) clips[Stem(key)] = by = new Dictionary<int, string>();
                    by[n] = full;
                } else if (a[0] == "clip") {
                    Dictionary<int, string> by;
                    if (!loose.TryGetValue("/" + key, out by)) loose["/" + key] = by = new Dictionary<int, string>();
                    by[n] = full;
                }
            }
        }
        if (Rowed) Loader.Log("themes: " + string.Join(" / ", names.ToArray()) + "; " + files + " file(s), " + pics.Count +
                              " picture(s) and " + clips.Count + " clip(s) of them inside the game's data, " + music.Count + " with music");
    }

    static bool PngSize(string path, out int w, out int h) {
        w = h = 0;
        try {
            var b = new byte[24];
            using (var f = System.IO.File.OpenRead(path)) if (f.Read(b, 0, 24) != 24 || b[1] != 'P') return false;
            w = b[16] << 24 | b[17] << 16 | b[18] << 8 | b[19]; h = b[20] << 24 | b[21] << 16 | b[22] << 8 | b[23];
            return true;
        } catch (Exception) { return false; }
    }

    public static void Saved(Dictionary<string, string> got) {
        string s; int n;
        if (!Rowed) return;
        if (got.TryGetValue("theme", out s) && int.TryParse(s, out n) && n >= 1 && n <= names.Count) At = n;
        string over, mover;                                               // PAD-2577: the theme whose dates hold today
        got.TryGetValue("theme_skip", out over); got.TryGetValue("music_skip", out mover);
        PadCalendar.Dates.RemoveAll(r => r.Theme < 2 || r.Theme > names.Count);
        At = PadCalendar.Start(DateTime.Now, At, over, mover);
        if (PadCalendar.Dates.Count > 0) Loader.Log(PadCalendar.Said());
        Loader.Log("themes: theme " + At + " (" + names[At - 1] + ") on");
        State();
    }

    static void State() {
        try {
            string over;                // the operator's pick and what it was picked over: padthemes.h does the dates too
            int keep = PadCalendar.Keep(At, out over);
            System.IO.File.WriteAllText(StatePath + ".new", keep + " " + over + "\n");
            if (System.IO.File.Exists(StatePath)) System.IO.File.Delete(StatePath);
            System.IO.File.Move(StatePath + ".new", StatePath);
        } catch (Exception e) { Loader.Log("themes: " + StatePath + ": " + e.Message); }
    }

    public static void SaveLines(StringBuilder sb) {
        string over;
        if (!Rowed) return;
        sb.Append("theme = " + PadCalendar.Keep(At, out over) + "\n");
        if (over != "") sb.Append("theme_skip = " + over + "\n");
    }
    public static int Theme { get { return At; } }
    public static int StartMusic(int saved, int modes) { return PadCalendar.StartMusic(saved, music, modes); }
    public static string Now() { return Rowed ? ", theme " + At + " (" + names[At - 1] + ")" : ""; }

    public static void AddRows(List<PadLevels.Row> rows) {
        if (Rowed) rows.Add(new PadLevels.Row { Label = "Theme", Values = names.ToArray(), At = At - 1, Put = Put });
    }

    // A clip that is a file of its own changes as it is opened, and one that is playing is open already: open it again.
    static void Again(int was) {
        foreach (var p in Resources.FindObjectsOfTypeAll<VideoPlayer>()) {
            if (p == null || p.source != VideoSource.Url || string.IsNullOrEmpty(p.url) || !p.isPlaying) continue;
            string url = p.url, plain = Uri.UnescapeDataString(url), a = null, b = null;
            foreach (var kv in loose) {
                if (!plain.EndsWith(kv.Key)) continue;
                kv.Value.TryGetValue(was, out a); kv.Value.TryGetValue(At, out b);
                break;
            }
            if (a == b) continue;
            p.Stop(); p.url = ""; p.url = url; p.Play();
            Loader.Log("themes: " + Path.GetFileName(plain) + " was playing; opened again");
        }
    }

    static void Put(int i) {
        int was = At;
        At = i + 1;
        PadSounds.Mode = PadCalendar.MusicFor(At, PadSounds.Mode, music, PadSounds.Modes);
        State();
        try { if (loose.Count > 0) Again(was); } catch (Exception e) { Loader.Log("themes: a playing clip: " + e.Message); }
        nextScan = 0f; t0 = Time.realtimeSinceStartup; changed = 0; telling = pics.Count > 0;
        due.Clear();
        Loader.Log("themes: theme " + At + " (" + names[i] + ")");
    }

    // Every frame, from the runtime's own update.
    public static void Tick() {
        if (!Rowed || (pics.Count == 0 && clips.Count == 0)) return;
        if (Time.realtimeSinceStartup >= nextScan) {
            nextScan = Time.realtimeSinceStartup + 0.5f;
            if (clips.Count > 0) players = Resources.FindObjectsOfTypeAll<VideoPlayer>();
            if (pics.Count > 0 && due.Count == 0) Scan();
        }
        for (int i = 0; i < players.Length; i++) if (players[i] != null) Clip(players[i]);
        float end = Time.realtimeSinceStartup + 0.006f;
        while (due.Count > 0 && Time.realtimeSinceStartup < end) { var d = due.Dequeue(); if (d.Key != null) Load(d.Key, d.Value); }
        if (telling && due.Count == 0) {
            telling = false;
            Loader.Log("themes: theme " + At + "'s pictures are on (" + changed + " changed) in " +
                       (int)((Time.realtimeSinceStartup - t0) * 1000f) + " ms");
        }
    }

    static int Holds(Texture2D t) { int n = Mathf.RoundToInt(t.mipMapBias / Mark); return n >= 1 && n <= 8 && Mathf.Abs(t.mipMapBias) < 0.001f ? n : 1; }

    static void Scan() {
        foreach (var t in Resources.FindObjectsOfTypeAll<Texture2D>()) {
            List<Pic> list;
            if (t == null || !pics.TryGetValue(t.name, out list)) continue;
            foreach (var p in list) {
                if (p.W != t.width || p.H != t.height) continue;
                string want = p.Files.ContainsKey(At) ? p.Files[At] : p.Files.ContainsKey(1) ? p.Files[1] : null;
                int on = Holds(t);
                string has = p.Files.ContainsKey(on) ? p.Files[on] : p.Files.ContainsKey(1) ? p.Files[1] : null;
                if (want != null && want != has) due.Enqueue(new KeyValuePair<Texture2D, string>(t, want));
                else if (on != At && on != 1) t.mipMapBias = Mark * At;
                break;
            }
        }
    }

    // The game's own textures are only on the graphics card (not readable), so nothing can be loaded into one: the
    // picture is made in a texture of ours of the same format, and copied over on the card.
    static void Load(Texture2D t, string file) {
        if (bad.Contains(file)) return;
        Texture2D raw = null, made = null;
        try {
            bool mips = t.mipmapCount > 1, plain = t.format == TextureFormat.DXT1 || t.format == TextureFormat.RGB24;
            bool packed = t.format == TextureFormat.DXT1 || t.format == TextureFormat.DXT5;
            raw = new Texture2D(2, 2, TextureFormat.RGBA32, false);
            if (!ImageConversion.LoadImage(raw, System.IO.File.ReadAllBytes(file), false)) throw new Exception("not read");
            made = new Texture2D(t.width, t.height, plain ? TextureFormat.RGB24 : TextureFormat.RGBA32, mips,
                                 !GraphicsFormatUtility.IsSRGBFormat(t.graphicsFormat));
            made.SetPixels32(raw.GetPixels32());
            made.Apply(mips, false);
            if (packed) { made.Compress(false); made.Apply(false, false); }
            if (made.format != t.format || made.mipmapCount != t.mipmapCount || made.graphicsFormat != t.graphicsFormat)
                throw new Exception("the game keeps it as " + t.graphicsFormat + ", ours is " + made.graphicsFormat);
            Graphics.CopyTexture(made, t);
            t.mipMapBias = Mark * At;
            changed++;
        } catch (Exception e) { bad.Add(file); Loader.Log("themes: " + t.name + " (" + t.width + "x" + t.height + "): " + e.Message + "; it stays as it is"); }
        if (raw != null) UnityEngine.Object.Destroy(raw);
        if (made != null) UnityEngine.Object.Destroy(made);
    }

    // A player on one of the game's clips: ours instead.  One of ours whose theme is off again: the game's own back.
    static void Clip(VideoPlayer p) {
        VideoClip own = null;
        Dictionary<int, string> by; string file = null;
        if (p.source == VideoSource.VideoClip) { own = p.clip; ours.Remove(p); }
        else if (!ours.TryGetValue(p, out own)) return;
        if (own == null || !clips.TryGetValue(own.name, out by)) return;
        by.TryGetValue(At, out file);
        string url = file == null ? null : "file://" + file;
        if (p.source == VideoSource.VideoClip ? url == null : p.url == url) return;
        if (p.source == VideoSource.Url && !p.url.Contains("/" + Dir + "/")) { ours.Remove(p); return; }   // the game's own file since
        bool going = p.isPlaying;
        Loader.Log("themes: clip " + own.name + " -> " + (file == null ? "the game's own" : Path.GetFileName(file)));
        if (url == null) { ours.Remove(p); p.source = VideoSource.VideoClip; p.clip = own; }
        else { ours[p] = own; p.source = VideoSource.Url; p.url = url; }
        if (going) p.Play(); else p.Prepare();
    }
}

}
