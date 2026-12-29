// PadSounds.cs - PAD-2134: music modes and the other sound options on Spooky's Unity titles, from the mode
// folder's sounds.cfg (plugins/mode_sounds.py writes it; the grammar is tools/jjp_emu/MODES.md, "Music modes and
// sounds"; every runtime reads the same lines):
//
//   modes   <n> <name|name|..>       the music modes, mode 1 the game's own: a Music Mode row on our settings page
//   set     <m> <key> <file>         in music mode m, the game sound <key> plays <file>
//   turn    <key> <file> ..          the game sound plays its own, then each file, in turn
//   random  <key>                    ... at random instead, never the same twice in a row
//   mturn   <m> <key> <file> ..      the same in music mode m only (its first is mode m's set file, or the game's)
//   mrandom <m> <key>
//   shot    <switch> <file> [<mode>] a hit on the switch (the game's own name) plays the file; with a mode, only
//                                    while that game mode runs
//   attract <file>                   a flipper press in attract plays the next one in turn
//   agap    <s>                      at most one flipper sound every s seconds
//   jpool   songs <key> ..           the game sounds that play a jukebox song instead
//   jsong   songs <weight> <file>    a song, drawn by weight (3, 2, 1), never one of the last five again
//
// A game sound is keyed by its path in the project; a Unity clip has only its name, so the key's file name
// without its extension is matched against clip.name, case ignored.  How the game plays a sound is read, not
// hooked: once a frame every AudioSource of the game (the glue's voice and music channels, and every other one in
// the scene, listed again each 2 s) is looked at, and one that starts a clip a key names gets our file instead, on
// the same source (its mixer group, its volume, its loop), so the game's queue sees its channel busy as it would.
// A sound the game plays with PlayOneShot sets no clip on its source, so it cannot be seen and plays as it is.
//
// The levels are baked into the files by the Write.  Each music mode has a Loudness row (-12 .. +12 dB, 0 by
// default) that moves the files that mode plays (in mode 1, the turn files); a raise stops at the source's full
// volume.  The operator's picks are kept in pad_settings.cfg with the page's other rows (music_mode,
// mode<n>_loudness).  The log says one line of ours per swap: "sounds: <key> -> <file> (music mode n)".
// trace_sounds in the mode folder (a rig proof's) logs every clip the game starts as well.
using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Text;
using UnityEngine;

namespace PadModes {

public static class PadSounds {
    public const string CfgName = "sounds.cfg", Dir = "sounds";
    public const int MaxModes = 8, LoudMin = -12, LoudMax = 12, Recent = 5;
    public const float Rescan = 2f;

    static readonly List<string> names = new List<string>();
    static readonly Dictionary<string, string> sets = new Dictionary<string, string>();               // "m\tkey"
    static readonly Dictionary<string, List<string>> turns = new Dictionary<string, List<string>>();  // key
    static readonly HashSet<string> randoms = new HashSet<string>();
    static readonly Dictionary<string, List<string>> mturns = new Dictionary<string, List<string>>(); // "m\tkey"
    static readonly HashSet<string> mrandoms = new HashSet<string>();
    class ShotLine { public string Switch, File, Mode; public int Num = -1; }
    static readonly List<ShotLine> shots = new List<ShotLine>();
    static readonly List<string> attract = new List<string>();
    static float agap;
    static readonly HashSet<string> songKeys = new HashSet<string>();
    class Song { public int Weight; public string File; }
    static readonly List<Song> songs = new List<Song>();
    static readonly Dictionary<string, string> byStem = new Dictionary<string, string>();

    public static bool Any;                                   // sounds.cfg says something
    public static int Mode = 1;                               // the Music Mode row, 1-based
    public static readonly int[] Loud = new int[MaxModes + 1]; // dB per music mode, [1..]
    public static bool Rowed { get { return names.Count >= 2; } }
    public static int Modes { get { return names.Count; } }

    static PadRuntime rt;
    static bool trace;
    static readonly System.Random dice = new System.Random();
    static readonly Dictionary<string, int> next = new Dictionary<string, int>(), last = new Dictionary<string, int>();
    static readonly List<string> recent = new List<string>();
    static readonly HashSet<string> said = new HashSet<string>();
    static readonly HashSet<AudioClip> ours = new HashSet<AudioClip>();
    class Seen {
        public AudioClip Clip, Ours; public bool Playing, Changed; public float Time, OrigVol, SetVol;
        public string Name = "", File = ""; public int In = 1;        // PAD-2639: Ours plays for this clip of the game's
    }
    static readonly Dictionary<AudioSource, Seen> seen = new Dictionary<AudioSource, Seen>();
    static List<AudioSource> sources = new List<AudioSource>();
    static float scanAt = -1f, attractAt = -100f;
    static int left = -1, right = -1, attractNext;
    static bool lDown, rDown;
    static GameObject root;
    static AudioSource own;

    static string Stem(string key) {
        string k = (key ?? "").Replace('\\', '/').Trim('/');
        int s = k.LastIndexOf('/');
        if (s >= 0) k = k.Substring(s + 1);
        int d = k.LastIndexOf('.');
        if (d > 0) k = k.Substring(0, d);
        return k.ToLowerInvariant();
    }

    static int Int(string s) { return int.Parse(s.Trim(), NumberStyles.AllowLeadingSign, CultureInfo.InvariantCulture); }
    static string Mk(int m, string key) { return m.ToString(CultureInfo.InvariantCulture) + "\t" + key; }

    // sounds.cfg, as mode_sounds.parse reads it: a line it cannot read is left out
    public static void Read(string modeDir) {
        names.Clear(); sets.Clear(); turns.Clear(); randoms.Clear(); mturns.Clear(); mrandoms.Clear(); shots.Clear();
        attract.Clear(); songKeys.Clear(); songs.Clear(); byStem.Clear();
        agap = 0f; Any = false; Mode = 1;
        for (int i = 0; i < Loud.Length; i++) Loud[i] = 0;
        string p = Path.Combine(modeDir ?? ".", CfgName);
        if (!File.Exists(p)) return;
        int bad = 0;
        foreach (var raw in File.ReadAllLines(p)) {
            string line = raw.TrimEnd('\r', '\n');
            if (line.Trim().Length == 0 || line.TrimStart().StartsWith("#")) continue;
            var f = line.Split('\t');
            var a = f.Skip(1).ToArray();
            try {
                switch (f[0]) {
                    case "modes":
                        names.Clear();
                        names.AddRange(a[1].Split('|').Take(Math.Min(Int(a[0]), MaxModes)));
                        break;
                    case "set": sets[Mk(Int(a[0]), a[1])] = a[2]; break;
                    case "turn": turns[a[0]] = a.Skip(1).Where(x => x.Length > 0).ToList(); break;
                    case "random": randoms.Add(a[0]); break;
                    case "mturn": mturns[Mk(Int(a[0]), a[1])] = a.Skip(2).Where(x => x.Length > 0).ToList(); break;
                    case "mrandom": mrandoms.Add(Mk(Int(a[0]), a[1])); break;
                    case "shot": shots.Add(new ShotLine { Switch = a[0], File = a[1], Mode = a.Length > 2 ? a[2] : "" }); break;
                    case "attract": attract.Add(a[0]); break;
                    case "agap": agap = Int(a[0]); break;
                    case "jpool": foreach (var k in a.Skip(1)) if (k.Length > 0) songKeys.Add(k); break;
                    case "jsong": songs.Add(new Song { Weight = Math.Max(1, Int(a[1])), File = a[2] }); break;
                }
            } catch (Exception) { bad++; }
        }
        var keys = sets.Keys.Concat(mturns.Keys).Select(x => x.Substring(x.IndexOf('\t') + 1))
            .Concat(turns.Keys).Concat(songKeys);
        foreach (var k in keys) {
            string st = Stem(k);
            if (st.Length == 0) continue;
            string had;
            if (byStem.TryGetValue(st, out had) && had != k)
                Loader.Log("sounds: " + k + " and " + had + " have the same name; the game's clip " + st + " plays " + had + "'s");
            else byStem[st] = k;
        }
        Any = names.Count >= 2 || byStem.Count > 0 || shots.Count > 0 || attract.Count > 0;
        Loader.Log("sounds: " + p + " - " + (names.Count >= 2 ? names.Count + " music modes (" + string.Join(", ", names.ToArray()) + ")" : "no music modes") +
            ", " + sets.Count + " set, " + (turns.Count + mturns.Count) + " in turn, " + shots.Count + " on shots, " +
            attract.Count + " in attract, " + songs.Count + " jukebox song(s) for " + songKeys.Count + " sound(s)" +
            (bad > 0 ? ", " + bad + " line(s) not read" : ""));
    }

    // ------------------------------------------------------------------ the settings page's rows (PadLevels)
    public static void Saved(Dictionary<string, string> got) {
        if (!Rowed || got == null) return;
        string s;
        int x;
        if (got.TryGetValue("music_mode", out s) && int.TryParse(s, NumberStyles.Integer, CultureInfo.InvariantCulture, out x) &&
            x >= 1 && x <= names.Count) Mode = x;
        Mode = PadThemes.StartMusic(Mode, names.Count);                  // PAD-2577: the music of a theme worn by date
        for (int m = 1; m <= names.Count; m++)
            if (got.TryGetValue("mode" + m + "_loudness", out s) &&
                int.TryParse(s, NumberStyles.AllowLeadingSign, CultureInfo.InvariantCulture, out x) && x >= LoudMin && x <= LoudMax)
                Loud[m] = x;
    }

    public static void SaveLines(StringBuilder sb) {
        if (!Rowed) return;
        string over;                                                     // PAD-2577: the operator's own, never the dated theme's
        sb.Append("music_mode = " + PadCalendar.KeepMusic(PadThemes.Theme, Mode, out over).ToString(CultureInfo.InvariantCulture) + "\n");
        if (over != "") sb.Append("music_skip = " + over + "\n");
        for (int m = 1; m <= names.Count; m++) sb.Append("mode" + m + "_loudness = " + Loud[m].ToString(CultureInfo.InvariantCulture) + "\n");
    }

    static string Db(int v) { return (v == 0 ? "0" : PadLevels.Signed(v)) + " dB"; }

    public static void AddRows(List<PadLevels.Row> rows) {
        if (!Rowed) return;
        rows.Add(new PadLevels.Row { Label = "Music Mode", At = Mode - 1, Put = i => Mode = i + 1,
            Values = names.Select((n, i) => (i + 1) + " " + n).ToArray() });
        for (int m = 1; m <= names.Count; m++) {
            int q = m;
            rows.Add(new PadLevels.Row { Label = "Mode " + m + " Loudness", At = Loud[m] - LoudMin, Put = i => Loud[q] = i + LoudMin,
                Values = Enumerable.Range(LoudMin, LoudMax - LoudMin + 1).Select(Db).ToArray() });
        }
    }

    public static string Now() {
        if (!Rowed) return "";
        var moved = Enumerable.Range(1, names.Count).Where(m => Loud[m] != 0).Select(m => "mode " + m + " " + Db(Loud[m])).ToArray();
        return ", music mode " + Mode + " (" + names[Mode - 1] + ")" + (moved.Length > 0 ? ", loudness " + string.Join(", ", moved) : "");
    }

    // ------------------------------------------------------------------ in the game
    static string FileOf(string f) { return f.IndexOf('/') >= 0 ? f : Dir + "/" + f; }

    public static void Ready(PadRuntime r) {
        rt = r;
        if (!Any) return;
        trace = File.Exists(Path.Combine(r.Dir, "trace_sounds"));
        foreach (var s in shots) {
            s.Num = PadRuntime.FindSwitch(s.Switch);
            if (s.Num < 0) Loader.Log("sounds: shot " + s.Switch + ": the game has no switch of that name; it never plays");
        }
        if (attract.Count > 0) {
            left = PadPage.Flipper("left"); right = PadPage.Flipper("right");
            if (left < 0 && right < 0) Loader.Log("sounds: no flipper buttons found; the attract sounds never play");
        }
        // the files a game sound plays are read now, so the first play is ours too (the songs when drawn)
        var files = sets.Values.Concat(turns.Values.SelectMany(x => x)).Concat(mturns.Values.SelectMany(x => x))
            .Concat(shots.Select(x => x.File)).Concat(attract).Distinct().ToList();
        foreach (var f in files) Files.Clip(r, FileOf(f), c => { if (c != null) ours.Add(c); });
        Loader.Log("sounds: ready, music mode " + Mode + (Rowed ? " (" + names[Mode - 1] + ")" : "") + ", " + files.Count +
            " file(s) loading; watching the game's audio sources" + (trace ? " (trace_sounds: every clip it starts is logged)" : ""));
    }

    static AudioSource Own() {
        if (own != null) return own;
        root = new GameObject("PadSounds");
        UnityEngine.Object.DontDestroyOnLoad(root);
        own = root.AddComponent<AudioSource>();
        own.playOnAwake = false; own.spatialBlend = 0f;
        return own;
    }

    static bool Mine(AudioSource s) {
        var g = s.gameObject;
        return g != null && (g.name == "PadSounds" || g.name == "PadModesFiles");
    }

    // once a frame
    public static void Tick() {
        if (!Any || rt == null) return;
        float now = PadTime.Now;
        if (now >= scanAt) { scanAt = now + Rescan; Scan(); }
        foreach (var src in sources) {
            if (src == null) continue;
            Seen s;
            var c = src.clip;
            bool pl = src.isPlaying;
            float t = pl ? src.time : 0f;
            if (!seen.TryGetValue(src, out s)) {
                seen[src] = s = new Seen { Clip = c, Playing = pl && t > 0.25f, Time = t };
                if (!(pl && t <= 0.25f)) continue;            // one already playing when first seen is left to play
            }
            bool start = pl && c != null && (c != s.Clip || !s.Playing || (!src.loop && t + 0.05f < s.Time));
            s.Clip = c; s.Playing = pl; s.Time = t;
            if (!start || ours.Contains(c)) continue;
            if (s.Changed && Mathf.Approximately(src.volume, s.SetVol)) src.volume = s.OrigVol;
            s.Changed = false;
            Started(src, s, c);
        }
        Attract(now);
    }

    static void Scan() {
        var l = new List<AudioSource>();
        try { var v = Glue.VoiceChannel(); if (v != null) l.Add(v); } catch (Exception) { }
        try { l.AddRange(Glue.MusicSources().Where(x => x != null)); } catch (Exception) { }
        try { l.AddRange(UnityEngine.Object.FindObjectsOfType<AudioSource>()); } catch (Exception) { }
        sources = l.Where(x => x != null && !Mine(x)).Distinct().ToList();
        foreach (var k in seen.Keys.Where(x => x == null).ToList()) seen.Remove(k);
    }

    static void Started(AudioSource src, Seen s, AudioClip c) {
        string name = c.name ?? "", key;
        if (trace) Loader.Log("sounds: the game plays " + name + " on " + (src.gameObject != null ? src.gameObject.name : "?") +
            (src.loop ? " (looped)" : ""));
        if (!byStem.TryGetValue(name.ToLowerInvariant(), out key)) return;
        bool loud, song;
        string file = Pick(key, out loud, out song);
        if (file == null) {
            if (said.Add(Mode + "\t" + key)) Loader.Log("sounds: " + key + " plays the game's own (music mode " + Mode + ")");
            return;
        }
        int db = loud ? Loud[Mode] : 0, mode = Mode;
        Files.Clip(rt, FileOf(file), got => {
            if (got == null) return;
            ours.Add(got);
            if (src == null || src.clip != c || !src.isPlaying) {
                Loader.Log("sounds: " + file + " was not read in time for " + key + "; it plays from the next time");
                return;
            }
            s.OrigVol = src.volume;
            bool loop = src.loop;
            src.clip = got; src.loop = loop; src.Play();
            if (db != 0) {
                s.SetVol = Math.Min(1f, s.OrigVol * (float)Math.Pow(10.0, db / 20.0));
                src.volume = s.SetVol; s.Changed = true;
            }
            s.Clip = got; s.Playing = true; s.Time = 0f;
            s.Ours = got; s.Name = name; s.File = file; s.In = mode;
            Loader.Log("sounds: " + key + " -> " + file + " (music mode " + Mode + ")" + (song ? " jukebox song" : "") +
                (db != 0 ? " at " + Db(db) : ""));
        });
    }

    // PAD-2639: what the light shows go by: the game's clip whose place one of ours has on src (null: src plays the
    // game's own), our file's name and the music mode it was picked in
    public static string StandsFor(AudioSource src, out string file, out int mode) {
        Seen s;
        file = ""; mode = 1;
        if (!Any || !seen.TryGetValue(src, out s) || s.Ours == null || src.clip != s.Ours) return null;
        file = s.File; mode = s.In;
        return s.Name;
    }

    // what the game sound plays now: null = its own.  Music mode m's own lines first, then the jukebox, then turns.
    static string Pick(string key, out bool loud, out bool song) {
        loud = true; song = false;
        string mk = Mk(Mode, key), sf;
        List<string> l;
        if (mturns.TryGetValue(mk, out l)) {
            sets.TryGetValue(mk, out sf);
            return Turn(mk, sf, l, mrandoms.Contains(mk));
        }
        if (Mode >= 2 && sets.TryGetValue(mk, out sf)) return sf;
        if (songKeys.Contains(key) && songs.Count > 0) { loud = false; song = true; return Draw(); }
        if (turns.TryGetValue(key, out l)) return Turn(key, null, l, randoms.Contains(key));
        return null;
    }

    // first (null: the game's own), then each file: in turn, or at random never the same twice in a row
    static string Turn(string id, string first, List<string> files, bool random) {
        var all = new List<string> { first };
        all.AddRange(files);
        int n = all.Count, i, was;
        if (random) {
            if (!last.TryGetValue(id, out was)) was = -1;
            i = dice.Next(n > 1 && was >= 0 ? n - 1 : n);
            if (n > 1 && was >= 0 && i >= was) i++;
        } else {
            next.TryGetValue(id, out i);
            i %= n;
            next[id] = i + 1;
        }
        last[id] = i;
        return all[i];
    }

    // a song by weight, none of the last five (as many as there are songs to keep one to draw)
    static string Draw() {
        var pool = songs.Where(x => !recent.Contains(x.File)).ToList();
        if (pool.Count == 0 && recent.Count > 0) pool = songs.Where(x => x.File != recent[recent.Count - 1]).ToList();
        if (pool.Count == 0) pool = songs.ToList();
        int r = dice.Next(pool.Sum(x => x.Weight));
        var pick = pool[pool.Count - 1];
        foreach (var x in pool) { if (r < x.Weight) { pick = x; break; } r -= x.Weight; }
        recent.Remove(pick.File);
        recent.Add(pick.File);
        while (recent.Count > Recent) recent.RemoveAt(0);
        return pick.File;
    }

    // a file of ours on our own source, at the game's voice level and in its mixer group
    static void Play(string file, string what) {
        if (rt == null) return;
        int mode = Mode;
        Files.Clip(rt, FileOf(file), c => {
            if (c == null) return;
            ours.Add(c);
            var src = Own();
            AudioSource vc = null;
            try { vc = Glue.VoiceChannel(); } catch (Exception) { }
            if (vc != null) src.outputAudioMixerGroup = vc.outputAudioMixerGroup;
            src.PlayOneShot(c, vc != null ? Math.Max(vc.volume, 0.2f) : 1f);
            Loader.Log("sounds: " + what + " -> " + file + " (music mode " + mode + ")");
        });
    }

    static string Norm(string s) {
        return new string((s ?? "").ToLowerInvariant().Where(ch => ch != ' ' && ch != '_' && ch != '-').ToArray());
    }

    // a switch hit while a game is on (PadRuntime.OnSwitch)
    public static void Shot(int sw) {
        if (!Any || shots.Count == 0) return;
        List<string> running = null;
        foreach (var s in shots) {
            if (s.Num != sw) continue;
            if (s.Mode.Length > 0) {
                if (running == null) { try { running = Glue.RunningModes().Select(Norm).ToList(); } catch (Exception) { running = new List<string>(); } }
                if (!running.Contains(Norm(s.Mode))) continue;
            }
            Play(s.File, "shot " + Glue.SwitchName(sw) + (s.Mode.Length > 0 ? " in " + s.Mode : ""));
        }
    }

    // the flipper buttons in attract: the next attract file in turn, at most one each agap seconds
    static void Attract(float now) {
        if (attract.Count == 0 || (left < 0 && right < 0)) return;
        bool l = left >= 0 && Glue.SwitchHeld(left), r = right >= 0 && Glue.SwitchHeld(right);
        bool pressed = (l && !lDown) || (r && !rDown);
        lDown = l; rDown = r;
        if (!pressed || !PadRuntime.Attract || PadPage.IsOpen || PadVideo.Any()) return;
        if (now - attractAt < agap) return;
        attractAt = now;
        string f = attract[attractNext++ % attract.Count];
        Play(f, "attract " + (l ? Glue.SwitchName(left) : Glue.SwitchName(right)));
    }
}
}
