// PAD-2139: light shows of your own on a Spooky Unity game's cabinet lights (the Expression lights tab's shows).
//
// LsCore is tools/jjp_emu/lightshow.h in C#, integer for integer (uint where the C is unsigned):
// tests/test_pad2139_maker_lights.py compiles it alone (-d:LS_CORE_ONLY) and checks every pattern against the C.
// PadLights (Unity) reads <mode folder>/lights.show, watches the game's music channels (Glue.MusicSources) and
// when one starts playing a song a show has, paints that show on the lights through the glue's LampSet, at the
// runtime's own layer; the lights go back to the game (LampRelease) when the song stops or the show's steps run out.
using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
#if !LS_CORE_ONLY
using UnityEngine;
#endif

public static class LsCore {
    public const int SOLID = 0, FADE_IN = 1, FADE_OUT = 2, CROSSFADE = 3, PULSE = 4, STROBE = 5, SWEEP_UP = 6,
        SWEEP_DOWN = 7, FILL_UP = 8, FILL_DOWN = 9, CHASE_UP = 10, CHASE_DOWN = 11, BOUNCE = 12, CENTER_OUT = 13,
        CENTER_IN = 14, ALTERNATE = 15, RAINBOW = 16, SPARKLE = 17, FIRE = 18, METER = 19, GAME_FX = 20,
        REC = 21;
    public static readonly string[] Names = { "solid", "fade_in", "fade_out", "crossfade", "pulse", "strobe",
        "sweep_up", "sweep_down", "fill_up", "fill_down", "chase_up", "chase_down", "bounce", "center_out",
        "center_in", "alternate", "rainbow", "sparkle", "fire", "meter" };
    public const uint GAME = 0xffffffffu;

    public class Step { public int Fx; public uint Ms, A, B, Rate, Blend; public Rec R; }

    // PAD-2688: a light by light pattern, cab_rec/<File> beside lights.show: "PADCREC1", period ms, frames, lights, then
    // the frames (Px has the whole file).  One that is not whole stays out, and its steps are dark.
    public class Rec {
        public string File = "";
        public uint Period, Frames, Lights;
        public byte[] Px;
        public Dictionary<int, int> Map;

        static uint U32(byte[] b, int at) { return (uint)(b[at] | b[at + 1] << 8 | b[at + 2] << 16 | b[at + 3] << 24); }

        public void Take(byte[] b) {
            const string magic = "PADCREC1";
            if (b.Length < 20) return;
            for (int i = 0; i < 8; i++) if (b[i] != magic[i]) return;
            uint per = U32(b, 8), n = U32(b, 12), li = U32(b, 16);
            if (per == 0 || n == 0 || li == 0 || li > 1024 || (ulong)b.Length != 20ul + (ulong)n * li * 3) return;
            Period = per; Frames = n; Lights = li; Px = b;
        }

        // light k's colour `at` ms in: dark past the end (again: it starts over) and for a light it has nothing for
        public uint Colour(uint k, uint at, bool again) {
            if (Px == null) return 0;
            int src = (int)k;
            if (Map != null && !Map.TryGetValue((int)k, out src)) return 0;
            if (src < 0 || src >= Lights) return 0;
            uint f = at / Period;
            if (again) f %= Frames;
            if (f >= Frames) return 0;
            int p = (int)(20 + (f * Lights + (uint)src) * 3);
            return (uint)(Px[p] << 16 | Px[p + 1] << 8 | Px[p + 2]);
        }
    }
    public class Light { public int Lane, Side; public uint U; public string Name; }
    public class Show {
        public string Name = "Show", Song = "", File = "";
        public bool Loop, Added;                     // PAD-2639: for a file added to the song (File, in sounds/)
        public int Mode;                             // the music mode that file is for, 0 any
        public List<Step>[] St = { new List<Step>(), new List<Step>(), new List<Step>(), new List<Step>() };
        public bool[] Split = { false, false };      // PAD-2675: this lane's right side plays St[lane + 2]
    }

    static uint Mix(uint a, uint b, int f256) {
        int outv = 0;
        if (f256 < 0) f256 = 0;
        if (f256 > 256) f256 = 256;
        for (int k = 0; k < 3; k++) {
            int ca = (int)((a >> (16 - 8 * k)) & 255u), cb = (int)((b >> (16 - 8 * k)) & 255u);
            outv |= ((ca + (cb - ca) * f256 / 256) & 255) << (16 - 8 * k);
        }
        return (uint)outv;
    }

    static uint Scale(uint c, int f256) { return Mix(0, c, f256); }

    static uint Hue(int h) {
        int s = ((h % 1536) + 1536) % 1536, i = s / 256, f = s % 256;
        switch (i) {
        case 0: return (255u << 16) | ((uint)f << 8);
        case 1: return ((uint)(255 - f) << 16) | (255u << 8);
        case 2: return (255u << 8) | (uint)f;
        case 3: return ((uint)(255 - f) << 8) | 255u;
        case 4: return ((uint)f << 16) | 255u;
        default: return (255u << 16) | (uint)(255 - f);
        }
    }

    static uint Hash(uint v) {
        unchecked {
            v ^= v >> 16; v *= 0x7feb352du; v ^= v >> 15; v *= 0x846ca68bu; v ^= v >> 16;
        }
        return v;
    }

    static uint Band(uint a, uint b, int w, int head, int trail) {
        if (w < 0) return b;
        if (w < head) return a;
        if (w < head + trail) return Mix(a, b, (w - head) * 256 / trail);
        return b;
    }

    public static uint Colour(Step st, int side, uint u, uint k, uint t) {
        unchecked {
            uint rate = st.Rate != 0 ? st.Rate : 100;
            int f = st.Ms != 0 ? (int)(t >= st.Ms ? 256u : t * 256u / st.Ms) : 256;
            int p, d, v, up = (int)u, down = 999 - (int)u;
            switch (st.Fx) {
            case REC: return st.R != null ? st.R.Colour(k, st.Rate + t, st.B != 0) : 0u;
            case SOLID: return st.A;
            case FADE_IN: return Scale(st.A, f);
            case FADE_OUT: return Scale(st.A, 256 - f);
            case CROSSFADE: return Mix(st.A, st.B, f);
            case PULSE:
                v = (int)((t % (rate * 2u)) * 512u / (rate * 2u));
                return Mix(st.B, st.A, v < 256 ? v : 512 - v);
            case STROBE: return (t / rate) % 2u != 0 ? st.B : st.A;
            case SWEEP_UP:
            case SWEEP_DOWN:
                p = f * 1500 / 256 - 100;
                return Band(st.A, st.B, p - (st.Fx == SWEEP_UP ? up : down), 120, 300);
            case FILL_UP:
            case FILL_DOWN:
                return (st.Fx == FILL_UP ? up : down) < f * 1000 / 256 ? st.A : st.B;
            case CHASE_UP:
            case CHASE_DOWN:
                v = (int)((t * 125u / rate) % 125u);
                d = st.Fx == CHASE_UP ? (up - v + 125) % 125 : (up + v) % 125;
                return d < 40 ? st.A : st.B;
            case BOUNCE:
                p = (f < 128 ? f * 2 : (256 - f) * 2) * 1000 / 256;
                d = up - p;
                if (d < 0) d = -d;
                if (d < 100) return st.A;
                if (d < 300) return Mix(st.A, st.B, (d - 100) * 256 / 200);
                return st.B;
            case CENTER_OUT:
            case CENTER_IN:
                d = up - 500;
                if (d < 0) d = -d;
                if (st.Fx == CENTER_OUT) return Band(st.A, st.B, f * 800 / 256 - 60 - d, 60, 200);
                return Band(st.A, st.B, d - ((256 - f) * 800 / 256 - 60), 60, 200);
            case ALTERNATE:
                v = (int)((t / rate) % 2u);
                d = side != 0 ? (side < 0 ? 1 : 0) : (int)(k % 2u);
                return d == v ? st.A : st.B;
            case RAINBOW:
                return Hue((int)(u * 1536u / 1000u) + (int)(t * 1536u / (rate * 10u)));
            case SPARKLE:
                return Hash(k * 7919u + (t / 60u) * 104729u) % 100u < 18u ? st.A : st.B;
            case FIRE:
                v = (int)(Hash(k * 7919u + (t / 50u) * 104729u) % 90u);
                return Scale(Mix(st.B, st.A, down * 256 / 1000 + v - 45), 150 + v);
            case METER:
                p = 250 + (int)(Hash((t / rate) * 2654435761u + (uint)(side + 1)) % 750u);
                if (up >= p) return 0;
                return up > p - 90 ? st.B : st.A;
            }
            return 0;
        }
    }

    public static uint Blend(Step st, Step prev, int side, uint u, uint k, uint t) {
        uint c = Colour(st, side, u, k, t);
        if (st.Blend != 0 && t < st.Blend)
            c = Mix(prev != null ? Colour(prev, side, u, k, prev.Ms) : 0u, c, (int)unchecked(t * 256u / st.Blend));
        return c;
    }

    static readonly string[] Ext = { ".ogg", ".wav", ".flac", ".opus", ".mp3", ".m4a", ".aif", ".aiff" };

    // a sound's, clip's or file's name -> its song key: the stem, lower case, a leading "se_" off (lightshow.h's ls_key)
    public static string Key(string name) {
        string b = (name ?? "").Replace('\\', '/');
        int sl = b.LastIndexOf('/');
        if (sl >= 0) b = b.Substring(sl + 1);
        b = b.Trim();
        foreach (var e in Ext)
            if (b.Length > e.Length && b.EndsWith(e, StringComparison.OrdinalIgnoreCase)) { b = b.Substring(0, b.Length - e.Length); break; }
        if (b.Length > 3 && (b[0] == 's' || b[0] == 'S') && (b[1] == 'e' || b[1] == 'E') && b[2] == '_') b = b.Substring(3);
        if (b.Length > 95) b = b.Substring(0, 95);
        return b.ToLowerInvariant();
    }

    static int Fx(string w) { return w == "rec" ? REC : Array.IndexOf(Names, w); }

    static readonly string[] Lanes = { "blades", "speakers", "blades_r", "speakers_r" };

    public static void Parse(string text, List<Light> lights, List<Show> shows) {
        Parse(text, lights, shows, new Dictionary<int, Rec>());
    }

    // the patterns' files, in cab_rec under dir
    public static void LoadRecs(Dictionary<int, Rec> recs, string dir) {
        foreach (var r in recs.Values) {
            string p = Path.Combine(Path.Combine(dir, "cab_rec"), Path.GetFileName(r.File));
            try { if (File.Exists(p)) r.Take(File.ReadAllBytes(p)); } catch (IOException) { }
        }
    }

    public static void Parse(string text, List<Light> lights, List<Show> shows, Dictionary<int, Rec> recs) {
        Show cur = null;
        foreach (var raw in text.Split('\n')) {
            string line = raw.TrimEnd('\r', ' ', '\t');
            if (line.Length == 0 || line[0] == '#') continue;
            string t = line.TrimStart();
            int sp = t.IndexOfAny(new[] { ' ', '\t' });
            string w = sp < 0 ? t : t.Substring(0, sp), rest = sp < 0 ? "" : t.Substring(sp).TrimStart();
            var f = rest.Split(new[] { ' ', '\t' }, StringSplitOptions.RemoveEmptyEntries);
            int a, b, c;
            if (w == "light" && lights.Count < 1024) {
                if (f.Length >= 4 && int.TryParse(f[0], out a) && int.TryParse(f[1], out b) && int.TryParse(f[2], out c)) {
                    string nm = rest;
                    for (int i = 0; i < 3; i++) nm = nm.Substring(nm.IndexOfAny(new[] { ' ', '\t' })).TrimStart();
                    lights.Add(new Light { Lane = a != 0 ? 1 : 0, Side = b < 0 ? -1 : (b > 0 ? 1 : 0),
                                           U = (uint)(c < 0 ? 0 : (c > 999 ? 999 : c)), Name = nm });
                }
            } else if (w == "rec" && f.Length >= 2 && int.TryParse(f[0], out a)) {
                recs[a] = new Rec { File = rest.Substring(rest.IndexOfAny(new[] { ' ', '\t' })).TrimStart() };
            } else if (w == "recmap" && f.Length >= 2 && int.TryParse(f[0], out a) && int.TryParse(f[1], out b) && recs.ContainsKey(a)) {
                if (recs[a].Map == null) recs[a].Map = new Dictionary<int, int>();
                for (int i = 2; i < f.Length; i++) if (int.TryParse(f[i], out c)) recs[a].Map[b + i - 2] = c;
            } else if (w == "show") {
                cur = null;
                if (shows.Count < 128 && f.Length >= 1 && int.TryParse(f[0], out a)) {
                    string nm = f.Length > 1 ? rest.Substring(rest.IndexOfAny(new[] { ' ', '\t' })).TrimStart() : "Show";
                    cur = new Show { Loop = a == 1, Name = nm.Length > 31 ? nm.Substring(0, 31) : nm };
                    shows.Add(cur);
                }
            } else if (w == "song" && cur != null) {
                cur.Song = Key(rest);
            } else if (w == "added" && cur != null) {
                cur.Added = true;
            } else if (w == "play" && cur != null && f.Length >= 2 && int.TryParse(f[0], out a)) {
                cur.Mode = a; cur.File = rest.Substring(rest.IndexOfAny(new[] { ' ', '\t' })).TrimStart();
            } else if (w == "split" && cur != null && f.Length >= 1) {
                int lane = Array.IndexOf(Lanes, f[0]);
                if (lane >= 0 && lane < 2) cur.Split[lane] = true;
            } else if (Array.IndexOf(Lanes, w) >= 0 && cur != null && f.Length >= 6) {
                int lane = Array.IndexOf(Lanes, w);
                uint ms, ca, cb, rate, blend;
                if (Fx(f[0]) >= 0 && uint.TryParse(f[1], out ms)
                    && uint.TryParse(f[2], NumberStyles.HexNumber, CultureInfo.InvariantCulture, out ca)
                    && uint.TryParse(f[3], NumberStyles.HexNumber, CultureInfo.InvariantCulture, out cb)
                    && uint.TryParse(f[4], out rate) && uint.TryParse(f[5], out blend) && cur.St[lane].Count < 128) {
                    var s = new Step { Fx = Fx(f[0]), Ms = ms != 0 ? ms : 1, A = ca & 0xffffffu, B = cb & 0xffffffu, Rate = rate };
                    s.Blend = blend < s.Ms ? blend : s.Ms;
                    if (s.Fx == REC) recs.TryGetValue((int)s.A, out s.R);
                    cur.St[lane].Add(s);
                }
            }
        }
    }

    // file: the added file that plays in the song's place (its name in sounds/), picked in music mode `mode`; "" the
    // game's own recording.  The file's own show, else the song's (PAD-2639)
    public static int Find(List<Show> shows, string name, int mode, string file) {
        string k = Key(name);
        if (k.Length == 0) return -1;
        int any = -1, song = -1;
        for (int i = 0; i < shows.Count; i++) {
            var s = shows[i];
            if (s.Song != k) continue;
            if (!s.Added) { if (song < 0) song = i; continue; }
            if (string.IsNullOrEmpty(file) || s.File != file) continue;
            if (s.Mode == mode) return i;
            if (s.Mode == 0 && any < 0) any = i;
        }
        return any >= 0 ? any : song;
    }

    static int LaneAt(Show s, int lane, ulong el, out uint t, out bool over) {
        var st = s.St[lane];
        ulong total = 0, at = 0;
        over = false; t = 0;
        if (st.Count == 0) return -1;
        foreach (var x in st) total += x.Ms != 0 ? x.Ms : 1u;
        if (el >= total) {
            if (!s.Loop) { over = true; return st.Count; }
            el %= total;
        }
        for (int i = 0; i < st.Count; i++) {
            uint ms = st[i].Ms != 0 ? st[i].Ms : 1u;
            if (el < at + ms) { t = (uint)(el - at); return i; }
            at += ms;
        }
        over = true;
        return st.Count;
    }

    // light k's colour el ms into the show (0xRRGGBB), or GAME: the game's own lights there
    public static uint ShowColour(List<Light> lights, Show s, int k, ulong el) {
        var l = lights[k];
        uint t; bool over;
        int lane = l.Side > 0 && s.Split[l.Lane] ? l.Lane + 2 : l.Lane;
        int i = LaneAt(s, lane, el, out t, out over);
        if (i < 0 || over) return GAME;
        return Blend(s.St[lane][i], i > 0 ? s.St[lane][i - 1] : null, l.Side, l.U, (uint)k, t);
    }

    public static bool Done(Show s, ulong el) {
        for (int lane = 0; lane < 4; lane++) {
            uint t; bool over;
            if (lane > 1 && !s.Split[lane - 2]) continue;
            if (LaneAt(s, lane, el, out t, out over) >= 0 && !over) return false;
        }
        return true;
    }
}

#if !LS_CORE_ONLY
namespace PadModes {
public static class PadLights {
    static readonly List<LsCore.Light> lights = new List<LsCore.Light>();
    static readonly List<LsCore.Show> shows = new List<LsCore.Show>();
    static readonly List<int> ours = new List<int>();         // lights this game has (index into lights)
    static readonly Dictionary<int, uint> painted = new Dictionary<int, uint>();
    static bool resolved, on;
    static int cur = -1, logged, heard;
    static string curKey = "";
    static float t0, lastPaint, quietSince = -1f;

    public static void Load(string dir) {
        string p = Path.Combine(dir, "lights.show");
        if (!File.Exists(p)) return;
        try {
            var recs = new Dictionary<int, LsCore.Rec>();
            LsCore.Parse(File.ReadAllText(p), lights, shows, recs);
            LsCore.LoadRecs(recs, dir);
            Loader.Log("light shows: " + shows.Count + " from " + p + ", " + lights.Count + " lights");
            foreach (var s in shows)
                Loader.Log("  show \"" + s.Name + "\" song " + (s.Song.Length > 0 ? s.Song : "(none)") + (s.Loop ? ", looped" : ""));
            foreach (var r in recs)
                Loader.Log("light pattern " + r.Key + " \"" + r.Value.File + "\": " + (r.Value.Px == null
                    ? "not loaded, its steps are dark" : r.Value.Frames + " frames of " + r.Value.Lights + " lights"));
            on = shows.Count > 0 && lights.Count > 0;
        } catch (Exception e) { Loader.Log("light shows: off - " + e.Message); }
    }

    static void Resolve() {
        resolved = true;
        var have = new HashSet<string>(Glue.Lamps());
        for (int k = 0; k < lights.Count; k++) if (have.Contains(lights[k].Name)) ours.Add(k);
        Loader.Log("light shows: " + ours.Count + " of " + lights.Count + " lights on this machine");
        if (ours.Count == 0) on = false;
    }

    // the game's name for the song on now (null: none), and the added file that plays in its place ("": the game's own)
    static string Playing(out string file, out int mode) {
        file = ""; mode = 1;
        foreach (var src in Glue.MusicSources())
            if (src != null && src.isPlaying && src.clip != null)
                return PadSounds.StandsFor(src, out file, out mode) ?? src.clip.name;     // PAD-2639: one of ours has its own clip
        return null;
    }

    static void Stop(string why) {
        var s = shows[cur];
        float el = PadTime.Now - t0;
        cur = -1;
        foreach (var k in painted.Keys) Glue.LampRelease(lights[k].Name);
        int n = painted.Count;
        painted.Clear();
        Loader.Log("light show \"" + s.Name + "\" over (" + why + ") after " + el.ToString("0.0", CultureInfo.InvariantCulture) +
                   " s: " + n + " lights back to the game");
    }

    // main thread, every frame (Loader.OnFrame)
    public static void Frame() {
        if (!on) return;
        if (!resolved) Resolve();
        if (!on) return;
        float now = PadTime.Now;
        string file;
        int mode;
        string clip = Playing(out file, out mode);
        string key = clip == null ? "" : LsCore.Key(clip) + (file == "" ? "" : "\t" + mode + "\t" + file);
        if (key.Length > 0) quietSince = -1f;
        else if (quietSince < 0) quietSince = now;
        if (key.Length > 0 && key != curKey) {           // a song started (or another took over)
            curKey = key;
            int i = LsCore.Find(shows, clip, mode, file);
            if (cur >= 0) Stop(i < 0 ? "another song" : "its song changed");
            if (i < 0 && heard < 12) { heard++; Loader.Log("light shows: the game plays " + clip + ", a song no show has"); }
            if (i >= 0) {
                cur = i; t0 = now; logged = 0;
                Loader.Log("light show \"" + shows[i].Name + "\" on: its song started (" + clip + (file == "" ? "" : " as " + file) + ")");
            }
        } else if (key.Length == 0 && curKey.Length > 0 && now - quietSince > 0.5f) {
            curKey = "";
            if (cur >= 0) { Stop("its song ended"); return; }
        }
        if (cur < 0 || now - lastPaint < 0.02f) return;
        lastPaint = now;
        var s = shows[cur];
        ulong el = (ulong)((now - t0) * 1000f);
        if (LsCore.Done(s, el)) { Stop("the show's steps ran out"); return; }
        var shown = new List<string>();
        foreach (int k in ours) {
            uint c = LsCore.ShowColour(lights, s, k, el);
            if (c == LsCore.GAME) {
                if (painted.Remove(k)) Glue.LampRelease(lights[k].Name);
                continue;
            }
            painted[k] = c;                          // set every frame: the game's own shows clear the layer
            PadAccess.Light(lights[k].Name, new Color32((byte)(c >> 16), (byte)(c >> 8), (byte)c, 255));   // PAD-2138
            if (shown.Count < 3) shown.Add(lights[k].Name + " #" + c.ToString("x6"));
        }
        if (logged < 3 && el / 1000 >= (ulong)logged) {
            logged++;
            Loader.Log("light show \"" + s.Name + "\" " + el + " ms in: " + string.Join(", ", shown.ToArray()));
        }
    }
}
}
#endif
