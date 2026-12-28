// PadCaptions.cs - PAD-2489: the words of a callout on the screen while it plays, on Spooky's Unity games.  title.cfg
// `captions = on [<whole or by_word>] [<size>] [<place>] [<color>] [<background>]` puts a Captions row (Off, On; Off by default) and a row for
// each part of the look on the settings page (tools/jjp_emu/mkjjpmodes.py CAPTIONS_ROW, CAPTION_PARTS).  The words are
// captions.cfg's, beside title.cfg: `<sound file>\t<ms>[,<when each word is said, ms>...]\t<words>` a line.  A callout is seen the way sounds.cfg sees one
// (PadSounds.cs): a source that starts a clip whose name is a line's file name.  A clip played with PlayOneShot is not
// seen (a handful in Scooby-Doo), and gets no words.
using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Text;
using UnityEngine;
using UnityEngine.UI;

namespace PadModes {

public static class PadCaptions {
    public const string FileName = "captions.cfg";
    sealed class Part { public string Key, Label, Help; public string[] Values, Words; public int Default, At; }
    sealed class Said { public float Secs; public string Words; public float[] Due; }   // Due: null when it is not known
    sealed class Seen { public AudioClip Clip; public bool Playing; public float Time; }

    static readonly string[] Names = { "Off", "On" };
    const int WORDS = 0, SIZE = 1, PLACE = 2, COLOR = 3, BACK = 4;
    static readonly Part[] parts = {
        new Part { Key = "capwords", Label = "Caption Word by Word", Help = "Off: the whole line at once.", Default = 1,
            Values = new[] { "Off", "On" }, Words = new[] { "whole", "by_word" } },
        new Part { Key = "capsize", Label = "Caption Size", Help = "How big the words are.", Default = 1,
            Values = new[] { "Small", "Medium", "Large", "Extra Large" }, Words = new[] { "small", "medium", "large", "extra_large" } },
        new Part { Key = "capplace", Label = "Caption Place", Help = "Where the words show.", Default = 0,
            Values = new[] { "Bottom", "Top" }, Words = new[] { "bottom", "top" } },
        new Part { Key = "capcolor", Label = "Caption Color", Help = "The color of the words.", Default = 0,
            Values = new[] { "White", "Yellow", "Cyan", "Green" }, Words = new[] { "white", "yellow", "cyan", "green" } },
        new Part { Key = "capback", Label = "Caption Background", Help = "What is behind the words.", Default = 1,
            Values = new[] { "None", "See-through", "Solid" }, Words = new[] { "outline", "see_through", "solid" } },
    };
    const float Quiet = 0.15f, Rescan = 1f;
    // of a screen 1080 high: a line of each size (Stern's 43, 52, 71 and 90 of 768), and the room at the edge and around
    static readonly float[] Lines = { 60f, 73f, 100f, 127f };
    const float Edge = 38f, PadX = 22f, PadY = 9f, Widest = 0.86f;
    static readonly string[] Colors = { "ffffff", "ffe62e", "4de8ff", "66f266" };
    static readonly float[] Backs = { 0f, 0.72f, 1f };

    public static bool On;                                   // title.cfg has it, and there are words
    static int at;
    static readonly Dictionary<string, Said> words = new Dictionary<string, Said>();
    static readonly Dictionary<string, Said> paths = new Dictionary<string, Said>();
    static readonly Dictionary<AudioSource, Seen> seen = new Dictionary<AudioSource, Seen>();
    static List<AudioSource> sources = new List<AudioSource>();
    static float scanAt;
    static bool told, failed;

    // title.cfg captions -> null when off or wrong, else each part's choice
    public static int[] Parse(string v) {
        var w = (v ?? "").Trim().ToLowerInvariant().Replace('-', '_').Split(new[] { ' ', '\t' }, StringSplitOptions.RemoveEmptyEntries);
        if (w.Length == 0 || (w[0] != "on" && w[0] != "yes")) return null;
        var look = parts.Select(p => p.Default).ToArray();
        var got = new HashSet<int>();
        foreach (var x in w.Skip(1)) {
            int p = Array.FindIndex(parts, q => q.Words.Contains(x));
            if (p < 0 || !got.Add(p)) return null;
            look[p] = Array.IndexOf(parts[p].Words, x);
        }
        return look;
    }

    // a path as it is compared: forward slashes, lower case, without the sound file's extension
    static string Bare(string path) {
        path = (path ?? "").Trim().Replace('\\', '/').ToLowerInvariant();
        return new[] { ".wav", ".ogg", ".mp3" }.Any(x => path.EndsWith(x)) ? path.Substring(0, path.Length - 4) : path;
    }

    // a clip built into the game is named by its file alone; one the game read off the disk (Halloween, Ultraman)
    // by its whole path, which has to end in the line's own
    static Said Find(string name) {
        Said w;
        name = Bare(name);
        if (name.IndexOf('/') < 0) return words.TryGetValue(name, out w) ? w : null;
        for (int i = 0; i >= 0; ) {
            if (paths.TryGetValue(name.Substring(i), out w)) return w;
            int k = name.IndexOf('/', i);
            i = k < 0 ? -1 : k + 1;
        }
        return null;
    }

    // PAD-2578: "<ms>,<t>,<t>..." -> when each of the words is said, or null: they show whole
    static float[] Times(string field, string text) {
        var f = field.Split(',');
        var due = new float[f.Length - 1];
        if (due.Length != text.Split(new[] { ' ' }, StringSplitOptions.RemoveEmptyEntries).Length) return null;
        for (int i = 0; i < due.Length; i++) {
            int ms;
            if (!int.TryParse(f[i + 1], NumberStyles.None, CultureInfo.InvariantCulture, out ms)) return null;
            due[i] = ms / 1000f;
            if (i > 0 && due[i] < due[i - 1]) return null;
        }
        return due;
    }

    public static void Load(Dictionary<string, string> title, string modeDir) {
        string v = PadRuntime.Get(title, "captions", "off").Trim(), file = Path.Combine(modeDir, FileName);
        var look = Parse(v);
        On = false; at = 0; words.Clear(); paths.Clear();
        if (look == null) {
            if (v != "" && v.ToLowerInvariant() != "off" && v.ToLowerInvariant() != "no")
                Loader.Log("title.cfg captions = " + v + ": want on, then whole or by_word, a size, place, color or background; no captions");
            return;
        }
        for (int i = 0; i < parts.Length; i++) parts[i].At = look[i];
        if (File.Exists(file))
            foreach (var line in File.ReadAllLines(file, Encoding.UTF8)) {
                var f = line.Split('\t');
                int ms;
                if (line.StartsWith("#") || f.Length < 3 || f[2].Trim() == "" ||
                    !int.TryParse(f[1].Split(',')[0].Trim(), NumberStyles.None, CultureInfo.InvariantCulture, out ms)) continue;
                string key = Bare(f[0]);
                words[key.Substring(key.LastIndexOf('/') + 1)] = paths[key] = new Said { Secs = ms / 1000f, Words = f[2].Trim(), Due = Times(f[1].Trim(), f[2].Trim()) };
            }
        On = words.Count > 0;
        if (!On) Loader.Log("captions: no words in " + FileName + "; no captions");
    }

    public static void Saved(Dictionary<string, string> got) {
        string s;
        if (!On) return;
        if (got.TryGetValue("captions", out s)) at = s.Trim() == "on" ? 1 : 0;
        foreach (var p in parts) {
            int i = got.TryGetValue(p.Key, out s) ? Array.IndexOf(p.Words, s.Trim()) : -1;
            if (i >= 0) p.At = i;
        }
    }
    public static void SaveLines(StringBuilder sb) {
        if (!On) return;
        sb.Append("captions = " + (at != 0 ? "on" : "off") + "\n");
        foreach (var p in parts) sb.Append(p.Key + " = " + p.Words[p.At] + "\n");
    }
    public static string Now() { return On ? ", captions " + Names[at] : ""; }
    static string Look() { return string.Join(" ", parts.Select(p => p.Words[p.At]).ToArray()); }

    public static void AddRows(List<PadLevels.Row> rows) {
        if (!On) return;
        rows.Add(new PadLevels.Row { Label = "Captions", Values = (string[])Names.Clone(), At = at, Put = i => at = i,
            Help = "Shows the words of each callout. Off by default." });
        foreach (var part in parts) {
            var p = part;
            rows.Add(new PadLevels.Row { Label = p.Label, Values = (string[])p.Values.Clone(), At = p.At, Put = i => p.At = i, Help = p.Help });
        }
    }

    // ---- what plays
    static AudioSource source;
    static AudioClip clip;
    static Said say;
    static float since, heard;

    // every frame, in attract too
    public static void Tick() {
        if (!On) return;
        if (!told) {
            told = true;
            Loader.Log("captions: the row is " + Names[at] + ", " + paths.Count + " callouts have words, " + Look());
        }
        try { Watch(Time.realtimeSinceStartup); Draw(Time.realtimeSinceStartup); }
        catch (Exception e) { if (!failed) { failed = true; Loader.Log("captions: FAIL: " + e); } }
    }

    static void Watch(float now) {
        if (now >= scanAt) {
            scanAt = now + Rescan;
            var l = new List<AudioSource>();
            try { var v = Glue.VoiceChannel(); if (v != null) l.Add(v); } catch (Exception) { }
            l.AddRange(UnityEngine.Object.FindObjectsOfType<AudioSource>());
            sources = l.Where(x => x != null).Distinct().ToList();
            foreach (var k in seen.Keys.Where(x => x == null).ToList()) seen.Remove(k);
        }
        foreach (var src in sources) {
            if (src == null) continue;
            var c = src.clip;
            bool pl = src.isPlaying;
            float t = pl ? src.time : 0f;
            Seen s;
            bool first = !seen.TryGetValue(src, out s);
            if (first) seen[src] = s = new Seen { Playing = pl && t > 0.25f, Clip = c, Time = t };
            bool start = pl && c != null && (c != s.Clip || !s.Playing || (!src.loop && t + 0.05f < s.Time));
            s.Clip = c; s.Playing = pl; s.Time = t;
            Said w;
            if (!start || at == 0 || (w = Find(c.name)) == null) continue;
            source = src; clip = c; say = w; since = heard = now; page = -1;
            Loader.Log("captions: " + w.Words);
        }
        if (say == null) return;
        if (source != null && source.clip == clip && source.isPlaying) heard = now;
        if (at == 0 || now - heard > Quiet || now - since > say.Secs + Quiet) say = null;
    }

    // ---- the words: two lines at a time, a longer text a page after another, as the first word of each is said, or each for
    // its share of the letters
    static GameObject root;
    static RectTransform box;
    static Image back;
    static TMPro.TextMeshProUGUI ink;
    static readonly List<TMPro.TextMeshProUGUI> edges = new List<TMPro.TextMeshProUGUI>();
    static List<string> pages = new List<string>();
    static string set = "";
    static int page = -1, shown;

    static int Count(string s) { return s.Split(new[] { ' ', '\n' }, StringSplitOptions.RemoveEmptyEntries).Length; }

    // the letters of a page its first n words are
    static int Upto(string s, int n) {
        if (n <= 0) return 0;
        for (int i = 0; i < s.Length; i++) if ((s[i] == ' ' || s[i] == '\n') && --n == 0) return i;
        return s.Length;
    }

    static TMPro.TextMeshProUGUI Text(string name, float dx, float dy) {
        var g = new GameObject(name);
        g.transform.SetParent(box, false);
        var rt = g.AddComponent<RectTransform>();
        rt.anchorMin = Vector2.zero; rt.anchorMax = Vector2.one;
        rt.offsetMin = rt.offsetMax = new Vector2(dx, dy);
        var t = g.AddComponent<TMPro.TextMeshProUGUI>();
        t.alignment = TMPro.TextAlignmentOptions.Center;
        t.enableWordWrapping = false;
        t.richText = false;
        t.raycastTarget = false;
        return t;
    }

    static void Build() {
        root = new GameObject("PadCaptions");
        UnityEngine.Object.DontDestroyOnLoad(root);
        var c = root.AddComponent<Canvas>();
        c.renderMode = RenderMode.ScreenSpaceOverlay;
        c.sortingOrder = 31001;                              // over the game, the modes' panel and their video
        var sc = root.AddComponent<CanvasScaler>();
        sc.uiScaleMode = CanvasScaler.ScaleMode.ScaleWithScreenSize;
        sc.referenceResolution = new Vector2(1920, 1080);
        sc.matchWidthOrHeight = 1f;                          // sized by the screen's height
        var g = new GameObject("box");
        g.transform.SetParent(root.transform, false);
        box = g.AddComponent<RectTransform>();
        back = g.AddComponent<Image>();
        back.raycastTarget = false;
        for (int x = -1; x <= 1; x++)
            for (int y = -1; y <= 1; y++)
                if (x != 0 || y != 0) edges.Add(Text("edge", 3f * x, 3f * y));
        ink = Text("words", 0f, 0f);
        root.SetActive(false);
    }

    static void Cut(float wide) {
        var lines = new List<string>();
        string line = "";
        foreach (var w in say.Words.Split(new[] { ' ' }, StringSplitOptions.RemoveEmptyEntries)) {
            string more = line == "" ? w : line + " " + w;
            if (line != "" && ink.GetPreferredValues(more).x > wide) { lines.Add(line); line = w; }
            else line = more;
        }
        if (line != "") lines.Add(line);
        pages = new List<string>();
        for (int i = 0; i < lines.Count; i += 2) pages.Add(i + 1 < lines.Count ? lines[i] + "\n" + lines[i + 1] : lines[i]);
    }

    static void Draw(float now) {
        bool want = say != null && !PadPage.IsOpen && !Practice.IsOpen;
        int said = want && say.Due != null ? say.Due.Count(t => t <= now - since) : 1;
        if (said == 0) want = false;                         // nothing said yet: no empty box
        if (!want) { if (root != null && root.activeSelf) root.SetActive(false); return; }
        if (root == null) Build();
        if (!root.activeSelf) root.SetActive(true);
        string look = Look();
        float high = Lines[parts[SIZE].At];
        if (look != set) {
            set = look; page = -1;
            TMPro.TMP_FontAsset font = PadPage.Style != null ? Port.Font(PadPage.Style.Get("font_timer", "")) : null;
            foreach (var t in edges.Concat(new[] { ink })) {
                if (font != null && t.font != font) t.font = font;
                t.fontSize = 100f;
                float tall = t.GetPreferredValues("Ay").y;   // the games' fonts differ: a line's height is what is set
                t.fontSize = tall > 1f ? 100f * high / tall : high * 0.85f;
                t.color = Color.black;
            }
            foreach (var t in edges) t.gameObject.SetActive(parts[BACK].At == 0);
            ink.color = Panel.Colour(Colors[parts[COLOR].At]);
            back.color = new Color(0f, 0f, 0f, Backs[parts[BACK].At]);
        }
        if (page < 0) Cut(((RectTransform)root.transform).rect.width * Widest);
        int all = Math.Max(1, pages.Sum(p => p.Length)), upto = 0, n = 0;
        for (; n < pages.Count - 1; n++) {
            if (say.Due != null) {
                int k = Count(pages[n]);
                if (said <= k) break;
                said -= k;
                continue;
            }
            upto += pages[n].Length;
            if (now - since < say.Secs * upto / all) break;
        }
        // the page is laid out whole and its words to come are left out of it, so none moves
        int letters = say.Due != null && parts[WORDS].At == 1 ? Upto(pages[n], said) : 99999;
        if (n == page && letters == shown) return;
        shown = letters;
        foreach (var t in edges) t.maxVisibleCharacters = letters;
        ink.maxVisibleCharacters = letters;
        if (n == page) return;
        page = n;
        foreach (var t in edges) t.text = pages[n];
        ink.text = pages[n];
        var size = ink.GetPreferredValues(pages[n]);
        bool top = parts[PLACE].At == 1;
        box.anchorMin = box.anchorMax = box.pivot = new Vector2(0.5f, top ? 1f : 0f);
        box.anchoredPosition = new Vector2(0f, top ? -Edge : Edge);
        box.sizeDelta = new Vector2(size.x + 2 * PadX, size.y + 2 * PadY);
    }
}
}
