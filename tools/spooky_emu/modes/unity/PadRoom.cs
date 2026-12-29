// PAD-2529: room lights on Spooky's Unity games.  scorefeed.cfg's lines, which core/room_lights.py writes:
//
//   light <n> wled|post <url>          look <n> <moment> <ms> <JSON>          jackpot sound <name>
//
// The rules, the numbers and the log's words are tools/spike2_emu/modes/sdk/room_lights.h's (read its header first): a
// light is told what is WANTED now, never what happened; there is no queue; what a WLED light showed is read before the
// first look and put back at the game's end.  The game's thread only notes what goes on; each light has a thread of its
// own for the network, so one that does not answer holds up neither the game nor the other lights.
//
// RoomLights uses nothing of Unity: tests/test_pad2529_lights_on_machine.py compiles it alone (-d:ROOM_CORE_ONLY).
// PadRoom is the game's side: the balls, and a jackpot by the clip an AudioSource starts (a sound the game plays with
// PlayOneShot sets no clip and is not heard; the jackpot callouts go through the voice channel, which does).
using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Net;
using System.Net.Sockets;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
#if !ROOM_CORE_ONLY
using UnityEngine;
#endif

public class RoomLights {
    const int Most = 4, SoundsMost = 256, WaitMs = 1500, LateMs = 1500, FlashMinMs = 500, GiveUpMs = 600000,
        JackpotGapMs = 400, MbOnMs = 500, MbOffMs = 300, AnswerMost = 16384;
    static readonly string[] Moments = { "over", "playing", "multiball", "jackpot", "tilt", "normal", "save" };
    static readonly string[] Keep = { "id", "on", "frz", "bri", "col", "fx", "sx", "ix", "pal" };
    static readonly System.Diagnostics.Stopwatch clock = System.Diagnostics.Stopwatch.StartNew();
    static long Now() { return clock.ElapsedMilliseconds; }
    static bool Flash(string look) { return look == "jackpot" || look == "tilt"; }

    class Look { public long Ms; public List<string> Bodies = new List<string>(); }

    class Light {
        public int No, Port, SaveBad, Bri = 128, Preset, Phase, ShotSeq, Taken, Lost, Fails;
        public bool Wled, NeedSave, Saved, Touched, PresetDue, Down, On = true;
        public string Host, Path, Shows = "over", Was = "over";         // Shows null: not known, a look is on its way
        public long PhaseAt, ShotUntil, Slowest, OverAt;
        public Dictionary<string, Look> Looks = new Dictionary<string, Look>();
        public List<Dictionary<string, string>> Segs = Json.OneSegment();

        // text with @on, @bri, @seg and @each(...) as the light showed them before the game; null: not usable
        public string Body(string text) {
            var o = new StringBuilder();
            for (int i = 0; i < text.Length; ) {
                if (text[i] != '@') o.Append(text[i++]);
                else if (string.CompareOrdinal(text, i, "@on", 0, 3) == 0) { o.Append(On ? "true" : "false"); i += 3; }
                else if (string.CompareOrdinal(text, i, "@bri", 0, 4) == 0) { o.Append(Bri); i += 4; }
                else if (string.CompareOrdinal(text, i, "@seg", 0, 4) == 0) {
                    o.Append("[" + string.Join(",", Segs.Select(s => "{" + string.Join(",", s.Select(
                        kv => "\"" + kv.Key + "\":" + kv.Value).ToArray()) + "}").ToArray()) + "]");
                    i += 4;
                } else if (string.CompareOrdinal(text, i, "@each(", 0, 6) == 0) {
                    int depth = 1, e = i + 6;
                    for (; e < text.Length; e++) {
                        if (text[e] == '(') depth++;
                        else if (text[e] == ')' && --depth == 0) break;
                    }
                    if (e >= text.Length) return null;
                    string part = text.Substring(i + 6, e - i - 6);
                    o.Append("[" + string.Join(",", Segs.Select(s => "{\"id\":" + s["id"] + "," + part + "}").ToArray()) + "]");
                    i = e + 1;
                } else return null;
            }
            return o.ToString();
        }

        // what of a WLED light's own state puts it back; false when this is not one
        public bool KeepState(string json) {
            var st = Json.Members(json);
            if (st == null) return false;
            string v;
            if (st.TryGetValue("state", out v) && v.StartsWith("{", StringComparison.Ordinal)) st = Json.Members(v);
            string on, bri, seg;
            int b, p;
            if (st == null || !st.TryGetValue("on", out on) || !st.TryGetValue("bri", out bri) || !st.TryGetValue("seg", out seg) ||
                on != "true" && on != "false" || !int.TryParse(bri, out b) || b < 0 || b > 255) return false;
            var segs = new List<Dictionary<string, string>>();
            foreach (var one in Json.Items(seg) ?? new List<string>()) {
                var m = Json.Members(one);
                int id;
                if (m == null || !m.ContainsKey("id") || !int.TryParse(m["id"], out id)) continue;
                segs.Add(Keep.Where(m.ContainsKey).ToDictionary(k => k, k => m[k]));
            }
            if (segs.Count == 0) return false;
            On = on == "true"; Bri = b; Segs = segs; Saved = true;
            Preset = st.TryGetValue("pl", out v) && int.TryParse(v, out p) && p > 0 ? p : 0;   // a playlist: its preset starts it again
            return true;
        }
    }

    // Just enough JSON: an object's members and an array's items, each value as it was written.
    static class Json {
        public static List<Dictionary<string, string>> OneSegment() {
            return new List<Dictionary<string, string>> { new Dictionary<string, string> { { "id", "0" } } };
        }
        static int Space(string s, int i) { while (i < s.Length && char.IsWhiteSpace(s[i])) i++; return i; }
        static int Str(string s, int i) {                    // past the string that starts at i
            for (i++; i < s.Length; i++) {
                if (s[i] == '\\') i++;
                else if (s[i] == '"') return i + 1;
            }
            throw new FormatException("a string without its end");
        }
        static int Value(string s, int i) {                  // past the value that starts at i
            int depth = 0;
            while (i < s.Length) {
                char c = s[i];
                if (c == '"') { i = Str(s, i); if (depth == 0) return i; continue; }
                if (c == '{' || c == '[') depth++;
                else if (c == '}' || c == ']') { if (depth == 0) return i; if (--depth == 0) return i + 1; }
                else if (depth == 0 && (c == ',' || char.IsWhiteSpace(c))) return i;
                i++;
            }
            if (depth > 0) throw new FormatException("cut short");
            return i;
        }
        static bool Walk(string s, char open, char close, Action<string, string> each) {
            try {
                int i = Space(s, 0);
                if (i >= s.Length || s[i] != open) return false;
                i = Space(s, i + 1);
                while (i < s.Length && s[i] != close) {
                    string name = null;
                    if (open == '{') {
                        if (s[i] != '"') return false;
                        int e = Str(s, i);
                        name = s.Substring(i + 1, e - i - 2);
                        i = Space(s, e);
                        if (i >= s.Length || s[i] != ':') return false;
                        i = Space(s, i + 1);
                    }
                    int end = Value(s, i);
                    if (end == i) return false;
                    each(name, s.Substring(i, end - i));
                    i = Space(s, end);
                    if (i < s.Length && s[i] == ',') i = Space(s, i + 1);
                    else if (i >= s.Length || s[i] != close) return false;
                }
                return i < s.Length;
            } catch (FormatException) { return false; }
        }
        public static Dictionary<string, string> Members(string s) {
            var d = new Dictionary<string, string>();
            return Walk(s, '{', '}', (k, v) => d[k] = v) ? d : null;
        }
        public static List<string> Items(string s) {
            var l = new List<string>();
            return Walk(s, '[', ']', (k, v) => l.Add(v)) ? l : null;
        }
    }

    readonly Action<string> log;
    readonly List<Light> lights;
    readonly HashSet<string> sounds;
    readonly object gate = new object();
    readonly bool room;             // PAD-2616: each moment is said in the log as "room: <moment>", with lights or none
    bool playing, mb;
    string shot;
    int shotSeq;
    long shotAt, baseAt, jpAt = -1000000, mbSince = -1;

    RoomLights(Action<string> log, List<Light> lights, HashSet<string> sounds, bool room) {
        this.room = room;
        this.log = log; this.lights = lights; this.sounds = sounds;
        foreach (var l in lights) {
            var one = l;
            new Thread(() => Run(one)) { IsBackground = true, Name = "pad-room-light-" + l.No }.Start();
        }
    }

    void Room(string what) { if (room) log("room: " + what); }

    // ------------------------------------------------------------------ the game's thread
    public bool Playing { get { return playing; } }
    public bool Listens { get { return sounds.Count > 0; } }

    // A game starts (or one going on is started over).
    public void Game() {
        lock (gate) {
            playing = true; mb = false; shot = null; baseAt = Now(); mbSince = -1;
            Room("playing");
            foreach (var l in lights) {
                if (l.Touched) continue;            // still as the last game left it: what was kept holds
                l.NeedSave = true; l.Saved = l.PresetDue = false; l.SaveBad = 0;
                l.On = true; l.Bri = 128; l.Segs = Json.OneSegment();
            }
            Monitor.PulseAll(gate);
        }
    }

    public void Over() {
        lock (gate) {
            if (!playing) return;
            playing = mb = false; shot = null; baseAt = Now();
            Room("over");
            foreach (var l in lights) {
                l.OverAt = baseAt;
                if (!l.Touched) l.NeedSave = false;
                log("room lights: light " + l.No + " - game over: " + l.Taken + " look(s) taken so far, " + l.Lost +
                    " not taken, the slowest answer " + l.Slowest + " ms");
                l.Slowest = 0;
            }
            Monitor.PulseAll(gate);
        }
    }

    // The balls in play, each frame (below 0: not known).
    public void Balls(int n) {
        if (!playing || n < 0) return;
        bool many = n >= 2;
        long now = Now();
        if (many == mb) mbSince = -1;
        else if (mbSince < 0) mbSince = now;
        else if (now - mbSince >= (many ? MbOnMs : MbOffMs))
            lock (gate) { mb = many; mbSince = -1; baseAt = now; Room(many ? "multiball on" : "multiball off"); Monitor.PulseAll(gate); }
    }

    public void Tilt() { Shot("tilt"); }

    // A clip's name as the settings have it: one the game loaded from a file is named by its whole path.
    public static string Plain(string clip) {
        if (string.IsNullOrEmpty(clip)) return clip;
        string n = clip.Substring(clip.LastIndexOfAny(new[] { '/', '\\' }) + 1);
        foreach (var end in new[] { ".wav", ".ogg", ".mp3", ".aif", ".aiff", ".flac" })
            if (n.EndsWith(end, StringComparison.OrdinalIgnoreCase)) return n.Substring(0, n.Length - end.Length);
        return n;
    }

    // The game plays a sound (by its clip's name): a jackpot's flashes the lights.
    public void Sound(string name) {
        if (!playing || string.IsNullOrEmpty(name) || !sounds.Contains(Plain(name))) return;
        long now = Now();
        bool late = now - jpAt < JackpotGapMs;      // one jackpot plays several sounds
        jpAt = now;
        if (!late) Shot("jackpot");
    }

    void Shot(string look) {
        lock (gate) {
            if (!playing) return;
            shot = look; shotAt = Now(); shotSeq++;
            Room(look);
            Monitor.PulseAll(gate);
        }
    }

    // ------------------------------------------------------------------ a light's thread
    string Wanted(Light l, long now) {
        if (playing && shot != null && l.Looks.ContainsKey(shot)) {
            bool on = l.Shows == shot && l.ShotUntil > now;
            if (l.ShotSeq != shotSeq) {
                if (on) l.ShotSeq = shotSeq;        // one flash
                else if (l.Shows != shot && now - shotAt < LateMs) return shot;
            }
            if (l.ShotSeq == shotSeq && on) return shot;
        }
        if (playing && mb && l.Looks.ContainsKey("multiball")) return "multiball";
        return playing && l.Looks.ContainsKey("playing") ? "playing" : "over";
    }

    // What to send (null: nothing) and which half of a pulse.
    string Pick(Light l, long now, out int phase) {
        phase = 0;
        string want = Wanted(l, now);
        if (!playing && !l.Touched && !l.PresetDue) return null;
        if (l.NeedSave && !l.Touched) {
            if (l.Wled || l.Looks.ContainsKey("save")) return "save";
            l.NeedSave = false;
        }
        if (want == "over" && !l.Touched) return l.PresetDue ? "preset" : null;     // as it was before the game already
        if (!playing && now - l.OverAt > GiveUpMs) {
            log("room lights: a light has not answered for ten minutes after the game; it is left as it is");
            l.Touched = false; l.Shows = "over";
            return null;
        }
        if (l.Shows != want) return want;
        Look k;
        if (!l.Looks.TryGetValue(want, out k) || k.Bodies.Count < 2 || want != "playing" && want != "multiball" ||
            now - l.PhaseAt < k.Ms) return null;
        phase = 1 - l.Phase;
        return want;
    }

    // Until when nothing changes by itself (a flash's end, a pulse's other half), at most.
    int Sleep(Light l, long now) {
        long at = now + 5000;
        Look k;
        if (Flash(l.Shows)) at = Math.Min(at, l.ShotUntil);
        else if (playing && l.Shows != null && l.Looks.TryGetValue(l.Shows, out k) && k.Bodies.Count > 1)
            at = Math.Min(at, l.PhaseAt + k.Ms);
        return (int)Math.Max(5, at - now);
    }

    void Run(Light l) {
        for (;;) {
            try { Turn(l); }
            catch (ThreadAbortException) { return; }
            catch (Exception e) {                       // never the game's trouble
                try { log("room lights: light " + l.No + " - " + e); } catch (Exception) { }
                Thread.Sleep(5000);
            }
        }
    }

    void Turn(Light l) {
        string doing, text = "", why = "a look did not fit", state = null;
        int phase, seq, status = 0;
        long began;
        bool get;
        lock (gate) {
            began = Now();
            doing = Pick(l, began, out phase);
            if (doing == null) { Monitor.Wait(gate, Sleep(l, began)); return; }
            seq = shotSeq;
            get = doing == "save" && l.Wled;
            if (doing == "preset") text = "{\"ps\":" + l.Preset + "}";
            else if (!get) {
                Look k;
                if (!(doing == "over" && l.Wled && !l.Saved && l.Looks.TryGetValue("normal", out k))) l.Looks.TryGetValue(doing, out k);
                text = k == null || phase >= k.Bodies.Count ? "" : l.Body(k.Bodies[phase]) ?? "";
            }
        }
        if (get || text.Length > 0) why = Ask(l, get ? null : text, doing != "save" && doing != "preset", out status, out state);
        lock (gate) {
            long now = Now();
            if (why == "" && get && !l.KeepState(state ?? "")) { why = "what it shows could not be read"; l.SaveBad++; }
            else if (why != "" && get && status != 0) l.SaveBad++;
            if (why == "") { Took(l, doing, phase, seq, began, now); return; }
            Failed(l, doing, why, status);
        }
        long until = Now() + (l.Fails < 5 ? 100 << l.Fails : playing ? 5000 : 15000);
        for (long left; (left = until - Now()) > 0; ) Thread.Sleep((int)Math.Min(250, left));   // a game's start does not hurry it
    }

    void Failed(Light l, string doing, string why, int status) {
        l.Lost++;
        if (!l.Down) log("room lights: light " + l.No + " - " + why + (status != 0 ? " (HTTP " + status + ")" : "") +
                         "; it is tried again until it takes one");
        l.Down = true; l.Fails = Math.Min(1000, l.Fails + 1);
        if (doing == "save" && l.SaveBad >= 3 && l.NeedSave) {
            l.NeedSave = false;
            log("room lights: light " + l.No + " - what it showed could not be read: it gets its normal look at the game's end");
        }
        if (doing == "preset" && l.Fails >= 3) l.PresetDue = false;
    }

    void Took(Light l, string doing, int phase, int seq, long began, long now) {
        if (l.Down) log("room lights: light " + l.No + " - it answers again");
        l.Down = false; l.Fails = 0; l.Slowest = Math.Max(l.Slowest, now - began);
        if (doing == "save") {
            l.NeedSave = false;
            if (l.Wled) log("room lights: light " + l.No + " - before the game: " + (l.On ? "on" : "off") + ", brightness " + l.Bri +
                            ", " + l.Segs.Count + " segment(s)" + (l.Preset > 0 ? ", a playlist running" : ""));
            return;
        }
        if (doing == "preset") { l.PresetDue = false; return; }
        l.Taken++;
        if (l.Was != doing)
            log("room lights: light " + l.No + " shows its " + doing + " look, " +
                (now - (Flash(doing) ? shotAt : Flash(l.Was) ? l.ShotUntil : baseAt)) + " ms after");
        l.Shows = doing; l.Phase = phase; l.PhaseAt = now;
        if (Flash(doing)) { l.ShotSeq = seq; l.ShotUntil = now + l.Looks[doing].Ms; }
        if (doing == "over") { l.Touched = false; l.PresetDue = l.Wled && l.Saved && l.Preset > 0; }
    }

    // One HTTP/1.0 request (body null: a GET): what went wrong or "", the HTTP status, a GET's answer.
    string Ask(Light l, string body, bool look, out int status, out string state) {
        status = 0; state = null;
        try {
            using (var c = new TcpClient(AddressFamily.InterNetwork)) {
                try {
                    var ar = c.BeginConnect(IPAddress.Parse(l.Host), l.Port, null, null);
                    if (!ar.AsyncWaitHandle.WaitOne(WaitMs)) return "it did not answer";
                    c.EndConnect(ar);
                } catch (SocketException e) {
                    return e.SocketErrorCode == SocketError.ConnectionRefused ? "it refused the connection" :
                        e.SocketErrorCode == SocketError.NetworkUnreachable || e.SocketErrorCode == SocketError.HostUnreachable ?
                        "no way to its address" : "the connection failed";
                }
                if (look) lock (gate) {                 // from here on it may have changed, answer or not
                    l.Touched = true; l.Was = l.Shows ?? l.Was; l.Shows = null;
                }
                c.NoDelay = true; c.SendTimeout = c.ReceiveTimeout = WaitMs;
                var data = Encoding.UTF8.GetBytes(body ?? "");
                var send = Encoding.ASCII.GetBytes((body == null ? "GET " : "POST ") + l.Path + " HTTP/1.0\r\nHost: " + l.Host +
                    ":" + l.Port + "\r\nUser-Agent: PAD-room-lights\r\nContent-Type: application/json\r\nContent-Length: " +
                    data.Length + "\r\nConnection: close\r\n\r\n").Concat(data).ToArray();
                long end = Now() + WaitMs;
                var st = c.GetStream();
                st.Write(send, 0, send.Length);
                var got = new byte[AnswerMost];
                int n = 0;
                string head = "";
                try {
                    while (n < got.Length && (body == null || n < 12)) {
                        st.ReadTimeout = (int)Math.Max(1, end - Now());
                        int r = st.Read(got, n, got.Length - n);
                        if (r <= 0) break;
                        n += r;
                        head = Encoding.ASCII.GetString(got, 0, n);
                        int at = head.IndexOf("\r\n\r\n", StringComparison.Ordinal);
                        var len = at < 0 ? null : Regex.Match(head.Substring(0, at + 2), @"\nContent-Length: *(\d{1,8})\s*\r", RegexOptions.IgnoreCase);
                        if (len != null && len.Success && n - at - 4 >= int.Parse(len.Groups[1].Value)) break;
                    }
                } catch (IOException) { if (body == null || n < 12) return "it sent no answer"; }
                var m = Regex.Match(head, @"^HTTP/\d\.\d (\d{3})");
                if (!m.Success) return n > 0 ? "its answer is not HTTP" : "it sent no answer";
                status = int.Parse(m.Groups[1].Value);
                if (status < 200 || status > 299) return "it refused what was sent";
                int b = head.IndexOf("\r\n\r\n", StringComparison.Ordinal);
                if (body == null && b >= 0) state = Encoding.UTF8.GetString(got, b + 4, n - b - 4);
                return "";
            }
        } catch (IOException) { return "it hung up"; }
        catch (SocketException) { return "it hung up"; }
    }

    // ------------------------------------------------------------------ scorefeed.cfg
    // The lights the mode folder's scorefeed.cfg asks for (with a score feed or without), or null.
    public static RoomLights Make(string dir, Action<string> log) {
        string path = System.IO.Path.Combine(dir, "scorefeed.cfg");
        if (!File.Exists(path)) return null;
        var lights = new SortedDictionary<int, Light>();
        var sounds = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        bool room = false;
        foreach (var raw in File.ReadAllLines(path)) {
            string ln = raw.Trim(), bad = "";
            if (ln == "room") { room = true; continue; }
            if (ln.StartsWith("jackpot sound ", StringComparison.Ordinal)) {
                if (sounds.Count < SoundsMost) sounds.Add(ln.Substring(14).Trim());
                continue;
            }
            var w = ln.Split(new[] { ' ' }, 5);
            if (w[0] != "light" && w[0] != "look") continue;
            int no, ms;
            if (w.Length < 2 || !int.TryParse(w[1], out no) || no < 1 || no > Most) bad = "its number is not 1 to 4";
            else if (w[0] == "light") {
                var m = w.Length < 4 ? null : Regex.Match(w[3], @"^http://(\d{1,3}(?:\.\d{1,3}){3})(?::(\d{1,5}))?(/\S*)?$");
                int port = m == null || !m.Success ? 0 : m.Groups[2].Success ? int.Parse(m.Groups[2].Value) : 80;
                if (w.Length < 3 || w[2] != "wled" && w[2] != "post") bad = "not a kind of light";
                else if (port < 1 || port > 65535 || m.Groups[1].Value.Split('.').Any(x => int.Parse(x) > 255))
                    bad = "its address is not an http:// one with an IPv4 address";
                else lights[no] = new Light { No = no, Wled = w[2] == "wled", Host = string.Join(".", m.Groups[1].Value.Split('.').Select(
                         x => int.Parse(x).ToString()).ToArray()), Port = port, Path = m.Groups[3].Success ? m.Groups[3].Value : "/" };
            } else if (!lights.ContainsKey(no)) bad = "a look of a light that is not there";
            else if (w.Length < 5 || !Moments.Contains(w[2]) || !int.TryParse(w[3], NumberStyles.None, CultureInfo.InvariantCulture, out ms) ||
                     !w[4].StartsWith("{", StringComparison.Ordinal)) bad = "not a look";
            else {
                Look k;
                if (!lights[no].Looks.TryGetValue(w[2], out k)) lights[no].Looks[w[2]] = k = new Look();
                if (k.Bodies.Count < 2) k.Bodies.Add(w[4]);
                k.Ms = Flash(w[2]) || k.Bodies.Count == 2 ? Math.Max(ms, FlashMinMs) : ms;
            }
            if (bad != "") log("room lights: " + ln.Substring(0, Math.Min(60, ln.Length)) + " - " + bad);
        }
        if (lights.Count == 0 && !room) return null;
        log("room lights: armed - " + lights.Count + " light(s), " + sounds.Count + " jackpot sound(s)");
        if (room) log("room: ready");
        return new RoomLights(log, lights.Values.ToList(), sounds, room);
    }
}

#if !ROOM_CORE_ONLY
namespace PadModes {
public static class PadRoom {
    class Heard { public AudioClip Clip; public bool Playing; public float Time; }
    static readonly Dictionary<AudioSource, Heard> heard = new Dictionary<AudioSource, Heard>();
    static List<AudioSource> sources = new List<AudioSource>();
    static float listAt = -10f;
    public static RoomLights On;

    public static void Make(string dir) {
        try { On = RoomLights.Make(dir, Loader.Log); } catch (Exception e) { Loader.Log("room lights: " + e.Message); }
    }

    public static void Tick() {
        if (!On.Playing) return;
        On.Balls(Glue.BallsInPlay());
        if (!On.Listens) return;
        float now = Time.realtimeSinceStartup;
        if (now - listAt >= 2f) {                       // the scene's sources, listed again each 2 s
            listAt = now;
            var l = new List<AudioSource>(UnityEngine.Object.FindObjectsOfType<AudioSource>());
            try { l.Add(Glue.VoiceChannel()); } catch (Exception) { }
            sources = l.Where(x => x != null).Distinct().ToList();
            foreach (var k in heard.Keys.Where(x => x == null).ToList()) heard.Remove(k);
        }
        foreach (var s in sources) {
            if (s == null) continue;
            var c = s.clip;
            bool plays = s.isPlaying && c != null;
            float at = plays ? s.time : 0f;
            Heard h;
            if (!heard.TryGetValue(s, out h)) heard[s] = h = new Heard { Clip = c, Playing = plays && at > 0.25f, Time = at };
            bool starts = plays && (c != h.Clip || !h.Playing || !s.loop && at + 0.05f < h.Time);
            h.Clip = c; h.Playing = plays; h.Time = at;
            if (starts) On.Sound(c.name);
        }
    }
}
}
#endif
