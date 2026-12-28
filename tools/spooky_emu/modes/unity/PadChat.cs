// PadChat.cs - PAD-2580: chat's vote on Spooky's Unity games, as pad_mode_runtime.c's ct_* does it on Stern's (PAD-2555).
// A streamer's viewers vote on what happens next.  The app counts; this asks it once a second how the vote stands (POST
// /chat at the score feed's own server), draws it over the game, and does what won.  The app says it has votes on in its
// answer to a live event ("chat":1); without that this never asks, draws or hooks anything.
//
// The asking is on a thread of its own, so a slow app delays neither the scores nor the game; the game is only called
// from Tick, on Unity's main thread.  A win is done once (its id) and tried for 30 s; how it went is told until the app
// has heard it.  The lights and the flippers come back after 15 s, at the ball's end and at the game's.
using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using System.Reflection;
using System.Text;
using UnityEngine;
using UnityEngine.UI;

namespace PadModes {

// ---- the answer (tests lift from here ...
public class ChatVote {
    public const int NameMax = 39, OptsMax = 4;
    public long Id, Left, Votes, Win, Chat;
    public bool Want;
    public string State = "", Do = "";
    public List<KeyValuePair<string, long>> Opts = new List<KeyValuePair<string, long>>();

    // the app's answer, or null when it is not one
    public static ChatVote Read(byte[] body) {
        try {
            var doc = new ChatJson(new UTF8Encoding(false, true).GetString(body)).Whole() as Dictionary<string, object>;
            if (doc == null) return null;
            var v = new ChatVote();
            foreach (var kv in doc)
                switch (kv.Key) {
                    case "id": v.Id = Num(kv.Value); break;
                    case "left": v.Left = Num(kv.Value); break;
                    case "votes": v.Votes = Num(kv.Value); break;
                    case "win": v.Win = Num(kv.Value); break;
                    case "chat": v.Chat = Num(kv.Value); break;
                    case "want": v.Want = Num(kv.Value) != 0; break;
                    case "state": v.State = (string)kv.Value; break;
                    case "do": v.Do = (string)kv.Value; break;
                    case "opts":
                        foreach (var x in (List<object>)kv.Value) {
                            var o = (List<object>)x;
                            if (o.Count != 2 || v.Opts.Count == OptsMax) return null;
                            string name = (string)o[0];
                            v.Opts.Add(new KeyValuePair<string, long>(name.Length > NameMax ? name.Substring(0, NameMax) : name, Num(o[1])));
                        }
                        break;
                }
            if (v.State == null || v.Do == null) return null;
            if (v.Win > v.Opts.Count) v.Win = 0;
            return v;
        } catch (Exception) { return null; }
    }

    static long Num(object o) {
        long n = (long)o;
        if (n < 0 || n > int.MaxValue) throw new FormatException("number");
        return n;
    }
}

// JSON as Dictionary, List, string, long, double, bool or null.  Throws on anything that is not JSON.
public sealed class ChatJson {
    const int Deep = 8;
    readonly string s;
    int i;
    public ChatJson(string text) { s = text; }

    public object Whole() {
        object v = Value(0);
        Space();
        if (i != s.Length) throw Bad();
        return v;
    }

    Exception Bad() { return new FormatException("not JSON at " + i); }
    void Space() { while (i < s.Length && (s[i] == ' ' || s[i] == '\t' || s[i] == '\r' || s[i] == '\n')) i++; }
    bool Next(char c) { Space(); if (i < s.Length && s[i] == c) { i++; return true; } return false; }
    void Must(char c) { if (!Next(c)) throw Bad(); }
    object Word(string w, object v) {
        if (string.CompareOrdinal(s, i, w, 0, w.Length) != 0) throw Bad();
        i += w.Length;
        return v;
    }

    object Value(int deep) {
        if (deep > Deep) throw Bad();
        Space();
        if (i >= s.Length) throw Bad();
        switch (s[i]) {
            case '{': {
                var d = new Dictionary<string, object>();
                i++;
                if (Next('}')) return d;
                do { Space(); string k = Str(); Must(':'); d[k] = Value(deep + 1); } while (Next(','));
                Must('}');
                return d;
            }
            case '[': {
                var l = new List<object>();
                i++;
                if (Next(']')) return l;
                do l.Add(Value(deep + 1)); while (Next(','));
                Must(']');
                return l;
            }
            case '"': return Str();
            case 't': return Word("true", true);
            case 'f': return Word("false", false);
            case 'n': return Word("null", null);
        }
        int at = i;
        while (i < s.Length && (char.IsDigit(s[i]) || "+-.eE".IndexOf(s[i]) >= 0)) i++;
        string n = s.Substring(at, i - at);
        long whole; double real;
        if (long.TryParse(n, NumberStyles.AllowLeadingSign, CultureInfo.InvariantCulture, out whole)) return whole;
        if (double.TryParse(n, NumberStyles.Float, CultureInfo.InvariantCulture, out real)) return real;
        throw Bad();
    }

    string Str() {
        if (i >= s.Length || s[i] != '"') throw Bad();
        var b = new StringBuilder();
        for (i++; i < s.Length; i++) {
            char c = s[i];
            if (c == '"') { i++; return b.ToString(); }
            if (c < ' ') throw Bad();
            if (c != '\\') { b.Append(c); continue; }
            if (++i >= s.Length) throw Bad();
            int at = "\"\\/bfnrt".IndexOf(s[i]);
            if (at >= 0) { b.Append("\"\\/\b\f\n\r\t"[at]); continue; }
            if (s[i] != 'u' || i + 4 >= s.Length) throw Bad();
            b.Append((char)ushort.Parse(s.Substring(i + 1, 4), NumberStyles.AllowHexSpecifier, CultureInfo.InvariantCulture));
            i += 4;
        }
        throw Bad();
    }
}
// ---- ... to here)

// The lights held dark on the games whose lamps live on the board (Halloween, Ultraman, Texas Chainsaw, Scooby-Doo): no
// call of theirs holds all lamps dark and gives them back.  So once votes are on, every message to the board is looked at
// on its way (the method quiet hours holds the coils in): the last one for each lamp is kept.  Dark: each lamp seen gets
// black, and what the game sends its lamps meanwhile is kept and not sent.  Back: what was kept is sent, oldest first.
// A lamp the game has not touched since votes came on stays as it is: nobody knows what to give back.
public static class ChatLamps {
    const int Base = 0, Over = 1000, Show = 2000, Gi = 3000, All = 999;       // a lamp's key: which of these, plus its number
    sealed class Kept { public byte[] Cmd; public long Seq; }
    static readonly Dictionary<int, Kept> kept = new Dictionary<int, Kept>();
    static readonly List<int> keys = new List<int>();
    static Detour hook;
    static long seq, seen;
    static bool dark;
    public static bool Armed { get { return hook != null; } }
    public static int Count { get { return kept.Count; } }

    public static void Arm() {
        if (hook != null) return;
        Put();
        Loader.Log("chat: the lamps are followed at " + hook.Name);
    }

    static void Put() {
        hook = new Detour(Glue.ChatSend(), typeof(ChatLamps).GetMethod("Send", BindingFlags.Static | BindingFlags.NonPublic));
    }

    static void Raw(byte[] cmd) { hook.Call(() => Glue.ChatPass(cmd)); }

    static void Send(byte[] cmd) {
        bool hold = false;
        seen++;
        try { hold = Look(cmd); } catch (Exception e) { Loader.Log("chat: a lamp message: " + e.Message); }
        if (!hold) { Raw(cmd); return; }
        var b = Blank(cmd);
        if (b != null) Raw(b);
    }

    // a light show's frame goes out black while it is dark: the show needs its frames to go on
    static byte[] Blank(byte[] c) {
        if (c[0] != 60 || c[1] != 62) return null;
        var b = new byte[c.Length];
        Array.Copy(c, b, 4);
        return b;
    }

    // keeps a lamp's message; true: it is not sent now
    static bool Look(byte[] c) {
        keys.Clear();
        if (c == null || c.Length < 3 || !Lamps(c)) return false;
        var k = new Kept { Cmd = (byte[])c.Clone(), Seq = ++seq };
        foreach (int x in keys) {
            if (x % 1000 == All) foreach (int y in kept.Keys.Where(y => y / 1000 == x / 1000).ToList()) kept.Remove(y);
            kept[x] = k;
        }
        return dark;
    }

    static void Run(int from, int first, int count) { for (int i = 0; i < Math.Max(1, count) && first + i < 256; i++) keys.Add(from + first + i); }

    // the lamps a message is for, into keys; false: it is not a lamp's
    static bool Lamps(byte[] c) {
        if (c[0] == 62)                                          // Warden
            switch (c[1]) {
                case 155: keys.Add(Base + All); return true;
                case 174: keys.Add(Over + All); return true;
                case 128: case 157: case 159: case 160: case 163: case 164: case 167: case 170: case 171: case 183: case 184:
                    Run(Base, c[2], 1); return true;
                case 172: case 173: case 175: case 176: case 177: case 178: case 179: case 180: case 181: case 182: case 185:
                    Run(Over, c[2], 1); return true;
                case 192: case 194: case 196: case 198: if (c.Length < 5) return false; Run(Base, c[2], c[3]); return true;
                case 193: case 195: case 197: case 199: if (c.Length < 5) return false; Run(Over, c[2], c[3]); return true;
                default: return false;
            }
        if (c[0] != 60 || c.Length < 4) return false;            // Pinotar: 3C, what, a tag, the lamp
        switch (c[1]) {
            case 48: Run(Base, c[3], c.Length > 7 ? c[7] : 1); return true;
            case 49: case 50: Run(Base, c[3], c.Length > 8 ? c[8] : 1); return true;
            case 51: Run(Base, c[3], c.Length > 7 ? c[7] : 1); return true;
            case 54: case 55: Run(Base, c[3], 1); return true;
            case 62: keys.Add(Show + c[3]); return true;
            case 63: if (c[3] == 0) foreach (int y in kept.Keys.Where(y => y / 1000 == Show / 1000).ToList()) kept.Remove(y); return false;
            case 11: case 12: Run(Gi, c[3], 1); return true;
            default: return false;
        }
    }

    // a lamp's message that puts it out
    static byte[] Black(int key, Kept k) {
        int from = key / 1000 * 1000;
        byte n = (byte)(key % 1000);
        if (k.Cmd[0] == 62) {
            if (key % 1000 == All) return new byte[] { 62, (byte)(from == Base ? 155 : 174), 0 };
            return Glue.ChatBlack(n, from == Over);
        }
        if (from == Gi) return k.Cmd[1] == 11 ? new byte[] { 60, 12, 131, n } : null;
        if (from == Show) return Blank(k.Cmd);
        return new byte[] { 60, 48, 139, n, 0, 0, 0, 1 };
    }

    // whether messages still come by here (another feature may have taken its own hook out from under this one): a lamp's
    // last message again, which changes nothing
    static bool There() {
        var k = kept.Values.OrderBy(x => x.Seq).LastOrDefault();
        if (k == null) return false;
        long was = seen;
        Glue.ChatPass(k.Cmd);
        if (seen != was) return true;
        Put();
        Glue.ChatPass(k.Cmd);
        return seen != was;
    }

    public static bool Dark(bool on) {
        if (on == dark) return true;
        if (on) {
            if (hook == null || !There()) return false;
            dark = true;
            foreach (var kv in kept.ToList()) { var b = Black(kv.Key, kv.Value); if (b != null) Raw(b); }
            Loader.Log("chat: " + kept.Count + " lamps are dark");
            return true;
        }
        dark = false;
        int n = 0;
        foreach (var k in kept.Values.Distinct().OrderBy(x => x.Seq).ToList()) { Raw(k.Cmd); n++; }
        Loader.Log("chat: " + kept.Count + " lamps given back (" + n + " messages)");
        return true;
    }
}

public sealed class PadChat {
    const long PollMs = 1000, WaitMs = 30000, TryMs = 500, LastMs = 15000;       // how long a win waits; how long a handicap lasts
    const float FadeMs = 250f;
    const int AnswerMs = 1500, CanMax = 96;
    public static PadChat On;
    static readonly System.Diagnostics.Stopwatch clock = System.Diagnostics.Stopwatch.StartNew();
    static long Ms() { return clock.ElapsedMilliseconds + 1; }                   // never 0: 0 is "not" below

    readonly string host, title;
    readonly int port;
    // between the threads, under the gate
    readonly object gate = new object();
    string ask;                         // a question for the thread
    bool asking, turnOn;                // asking: it is out
    ChatVote answer;
    string fault;
    // the main thread's
    bool on, want, over, wasIn;
    int tries, gameN;
    long nextAt;
    ChatVote s = new ChatVote();        // the vote last heard of
    long leftAt, did, done, tryAt, until, lightsAt, crossAt;
    bool ok, trying, waits;             // waits: our mode waits for a ball on its start shot
    string act = "", why = "";
    int ball, player;

    PadChat(string h, int p, string t) { host = h; port = p; title = t; }

    public static void Make() {
        if (Feed.On == null || !Feed.On.IsLive) return;
        On = new PadChat(Feed.On.Host, Feed.On.TcpPort, Feed.On.Title);
        new System.Threading.Thread(On.Run) { IsBackground = true, Name = "pad-chat" }.Start();
        Feed.Answers = On.Heard;
    }

    // ------------------------------------------------------------------ the threads
    // a live event's answer (the feed's thread): are votes on?  Only turned on here; the app's "off" to /chat turns them off
    void Heard(byte[] body) {
        var v = body != null && body.Length > 0 ? ChatVote.Read(body) : null;
        if (v != null && v.Chat != 0) lock (gate) turnOn = true;
    }

    void Run() {
        while (true) {
            string body;
            lock (gate) {
                while (ask == null) System.Threading.Monitor.Wait(gate);
                body = ask; ask = null;
            }
            byte[] got;
            string no;
            int code = Feed.Ask(host, port, "/chat", body, AnswerMs, "", 2048, out got, out no);
            var v = code == 200 ? ChatVote.Read(got) : null;
            lock (gate) {
                answer = v;
                fault = v != null ? null : code == 200 ? "its answer is not a vote" : no;
                asking = false;
            }
        }
    }

    // ------------------------------------------------------------------ each frame
    public void Tick(PadRuntime r) {
        long now = Ms();
        ChatVote got; string bad; bool turn;
        lock (gate) { got = answer; answer = null; bad = fault; fault = null; turn = turnOn; turnOn = false; }
        if (turn && !on) {
            on = want = true;
            tries = 0;
            nextAt = 0;
            Loader.Log("chat: the app has votes on");
            try { Glue.ChatLights(); } catch (Exception e) { Loader.Log("chat: the lamps cannot be followed: " + e.Message); }
        }
        if (!on && !up && alpha <= 0f && lightsAt == 0 && crossAt == 0) return;

        // a practice game and a challenge game of one of our modes are no vote's
        bool inGame = Feed.On.InGame && Practice.Game == null && r.Challenge == null;
        if (wasIn && (!inGame || Feed.On.Games != gameN)) GameOver(r);
        wasIn = inGame; gameN = Feed.On.Games;
        int b = inGame ? Glue.Ball() : 0, p = inGame ? Glue.Player() + 1 : 0;
        Give(now, !inGame || !r.Playing() || b != ball || p != player, r);
        ball = b; player = p;

        if (on && bad != null) Failed(now, bad);
        else if (on && got != null) Take(now, got, inGame);
        if (!on) trying = false;
        if (on && inGame) DoTick(now, r);
        if (on && (inGame || over) && now >= nextAt) {
            string body = Question(r, inGame && !over);
            lock (gate)
                if (!asking) {
                    ask = body; asking = true;
                    nextAt = now + PollMs;
                    over = false;
                    System.Threading.Monitor.Pulse(gate);
                }
        }
        try { Draw(now); }
        catch (Exception e) { if (!drawFailed) { drawFailed = true; Loader.Log("chat: the vote cannot be drawn: " + e); } }
    }

    void GameOver(PadRuntime r) {
        over = on;
        nextAt = 0;
        if (waits) Unwait(r);
        trying = false;
        done = 0;
        up = false;
    }

    void Failed(long now, string no) {
        nextAt = now + PollMs;
        if (++tries < 5) return;
        Loader.Log("chat: the app is not there (" + no + ") - no votes until it answers a live event again");
        on = over = up = false;
    }

    void Take(long now, ChatVote v, bool inGame) {
        tries = 0;
        if (v.State == "off") {
            Loader.Log("chat: votes are off");
            on = up = false;
            return;
        }
        if (!inGame) return;                                     // the game ended while it was asked
        if (v.Id != s.Id || v.State != s.State) {
            if (v.State == "open") Loader.Log("chat: vote " + v.Id + " is open, " + v.Opts.Count + " choices, " + v.Left + " s");
            else if (v.State == "won" && v.Win > 0) Loader.Log("chat: vote " + v.Id + " - \"" + v.Opts[(int)v.Win - 1].Key + "\" won with " +
                                                               v.Opts[(int)v.Win - 1].Value + " of " + v.Votes);
            else if (v.State == "none") Loader.Log("chat: vote " + v.Id + " - nobody voted");
        }
        want = v.Want;
        s = v;
        leftAt = now;
        if (done != 0 && (v.Do.Length == 0 || v.Id != done)) done = 0;          // heard
        if (v.Do.Length > 0 && v.Id != 0 && v.Id != did) {
            did = v.Id;
            done = 0;
            act = v.Do;
            why = "";
            trying = true;
            waits = false; heldSaid = null;
            tryAt = now;
            until = now + WaitMs;
        }
        if (v.Opts.Count > 0 && (v.State == "open" || v.State == "won" || v.State == "none")) {
            if (shown == null || v.Id != shown.Id) for (int k = 0; k < bar.Length; k++) bar[k] = 0f;
            shown = v;
            up = true;
        } else up = false;
    }

    // ------------------------------------------------------------------ the question
    static bool Ours(PadRuntime r) { return r.All.Any(m => m.Running || m.Carried); }

    string Question(PadRuntime r, bool inGame) {
        var q = new StringBuilder("{\"game\":" + Feed.Str(title) + ",\"player\":" + Math.Max(1, player) + ",\"ball\":" + ball +
                                  ",\"in_play\":" + (inGame ? 1 : 0) + ",\"busy\":" + (trying || Ours(r) ? 1 : 0));
        if (!inGame) q.Append(",\"over\":1");
        else if (Glue.PlayerScore() < 100) q.Append(",\"zero\":1");             // 10% of it is nothing
        if (done != 0) q.Append(",\"done\":{\"id\":" + done + ",\"ok\":" + (ok ? 1 : 0) + ",\"why\":" + Feed.Str(why) + "}");
        if (want && inGame) q.Append(",\"can\":[" + string.Join(",", Can(r).Take(CanMax).ToArray()) + "]");
        return q.Append("}").ToString();
    }

    static string Can1(string what, string name) { return "[" + Feed.Str(what) + "," + Feed.Str(name) + "]"; }

    // The game's own modes are not on it: each starts in its own code, set up by the shots before it.  Nothing here
    // starts one whole from outside.
    static List<string> Can(PadRuntime r) {
        var l = new List<string> { Can1("award points", ""), Can1("award save", ""), Can1("award ball", "") };
        if (Try(Glue.ChatExtraOk)) l.Add(Can1("award extra", ""));
        l.Add(Can1("handicap points", ""));
        l.Add(Can1("handicap flippers", ""));
        if (Try(Glue.ChatLightsOk)) l.Add(Can1("handicap lights", ""));
        for (int i = 0; i < r.All.Count; i++) {
            var m = r.All[i];
            if (m.Challenge) continue;                           // it plays only in its own game (hold Start)
            string name = string.IsNullOrEmpty(m.Title0) ? m.Name : m.Title0;
            l.Add(Can1("mode " + i, name.Length > ChatVote.NameMax ? name.Substring(0, ChatVote.NameMax) : name));
        }
        return l;
    }

    static bool Try(Func<bool> f) { try { return f(); } catch (Exception e) { Loader.Log("chat: " + e.Message); return false; } }

    // ------------------------------------------------------------------ what won
    void DoTick(long now, PadRuntime r) {
        if (!trying || now < tryAt) return;
        tryAt = now + TryMs;
        bool yes = false;
        string no = "";
        try { yes = Do(now, r, out no); }
        catch (Exception e) { no = "the game did not take it"; Loader.Log("chat: " + act + ": " + e); }
        if (!yes && now < until) return;
        if (waits) Unwait(r);
        trying = false;
        done = did;
        ok = yes;
        why = yes ? "" : no;
        if (act.StartsWith("mode ", StringComparison.Ordinal)) Loader.Log("chat: the vote's mode " + (yes ? "started" : "did not start - " + why));
        else Loader.Log("chat: " + act + (yes ? " done" : " not done - " + why));
    }

    // act, now: true done; false not (no says why: tried again until the wait is over)
    bool Do(long now, PadRuntime r, out string no) {
        no = r.Tilted ? "the ball was tilted" : "the game was between balls";
        if (r.Tilted || !r.Playing()) return false;
        long have = Glue.PlayerScore(), pts;
        if (act == "award points") {
            pts = Math.Max(100000, have / 10);
            no = "the game did not take the points";
            return Points(pts - pts % 10);
        }
        if (act == "handicap points") {
            pts = have / 10;
            pts -= pts % 10;
            no = "there was no score to take from";
            return pts > 0 && Points(-pts);
        }
        no = "a video mode was on";                              // it holds the ball and the flippers
        if (PadVideo.Any()) return false;
        if (act.StartsWith("mode ", StringComparison.Ordinal)) return Mode(r, out no);
        switch (act) {
            case "award save":
                Loader.Log("chat: ball save: " + Glue.BallSave(15, 1));
                return true;
            case "award ball":
                no = "no ball was in play";
                if (Glue.BallsInPlay() < 1) return false;
                Loader.Log("chat: a ball: " + Glue.AddBalls(1));
                return true;
            case "award extra":
                no = "the game refused the extra ball";
                return Glue.ChatExtraOk() && Glue.ChatExtra();
            case "handicap lights":
                no = "the lights were not free";
                if (!Glue.ChatDark(true)) return false;
                lightsAt = now;
                return true;
            case "handicap flippers":
                no = "the flippers were not free to be crossed";
                if (!Glue.ChatCross(true, true)) return false;
                crossAt = now;
                return true;
        }
        no = "the machine did not know it";
        return false;
    }

    static bool Points(long ask) {
        long was = Glue.PlayerScore();
        Glue.ChatPoints(ask);
        long now = Glue.PlayerScore();
        Loader.Log("chat: the score " + was + " -> " + now + " (asked " + ask + ")");
        if (now < was) Feed.On.Lowered();
        return ask > 0 ? now > was : now < was;
    }

    // one of our modes, by the gates every start of it has
    bool Mode(PadRuntime r, out string no) {
        int n;
        no = "the machine did not know it";
        if (!int.TryParse(act.Substring(5), NumberStyles.None, CultureInfo.InvariantCulture, out n) || n >= r.All.Count) return false;
        var m = r.All[n];
        if (waits && m.Running) return true;
        no = "another mode was still running";
        if (Ours(r)) return false;
        if (waits && m.Pending != null) { no = "no ball came to where it starts"; return false; }
        no = "a menu was open";
        if (r.Blocks != null && r.Blocks.Menu != null) return false;
        string held = m.Pending != null ? "it waits for a ball already" : r.Blocked(m);
        if (held != null) {
            no = "the mode could not start now";
            if (heldSaid == null) { heldSaid = held; Loader.Log("chat: " + m.Name + " waits - " + held); }
            return false;
        }
        no = "the mode did not start";
        r.Earned(m, "chat's vote", true);
        waits = !m.Running && m.Pending != null;                 // start_at: a ball starts it at its own shot
        return m.Running;
    }
    string heldSaid;

    void Unwait(PadRuntime r) {
        waits = false;
        foreach (var m in r.All) if (m.Pending == "chat's vote") m.Pending = null;
    }

    // the lights and the flippers back
    void Give(long now, bool all, PadRuntime r) {
        if (lightsAt != 0 && (all || now - lightsAt >= LastMs)) {
            lightsAt = 0;
            try { Glue.ChatDark(false); } catch (Exception e) { Loader.Log("chat: the lights: " + e); }
            Loader.Log("chat: the lights are the game's again");
        }
        if (crossAt != 0 && (all || now - crossAt >= LastMs)) {
            crossAt = 0;
            try { Glue.ChatCross(false, r.Playing()); } catch (Exception e) { Loader.Log("chat: the flippers: " + e); }
            Loader.Log("chat: the flippers are the game's again");
        }
    }

    // ------------------------------------------------------------------ the glass (the reference's ct_panel, 1360 x 768)
    const float X = 884f, Y = 36f, W = 440f, Row = 56f;
    const string Accent = "9a5cff", Yellow = "ffd040", White = "ffffff", Soft = "c9b8f0";
    bool up, drawFailed;
    float alpha, drawnAt = -1f;
    readonly float[] bar = new float[ChatVote.OptsMax];
    ChatVote shown;
    GameObject root;
    CanvasGroup group;
    RectTransform box, strip;
    readonly RectTransform[] rows = new RectTransform[ChatVote.OptsMax], bars = new RectTransform[ChatVote.OptsMax];
    readonly TMPro.TextMeshProUGUI[] nums = new TMPro.TextMeshProUGUI[ChatVote.OptsMax], names = new TMPro.TextMeshProUGUI[ChatVote.OptsMax],
                                     counts = new TMPro.TextMeshProUGUI[ChatVote.OptsMax];
    TMPro.TextMeshProUGUI head, secs, foot, chose, winner, tally, nobody;

    void Draw(long now) {
        float t = Time.realtimeSinceStartup, dt = drawnAt < 0f ? 0f : (t - drawnAt) * 1000f;
        drawnAt = t;
        float step = Mathf.Clamp01(dt / FadeMs);
        alpha = Mathf.Clamp01(alpha + (up ? step : -step));
        if (shown == null) return;
        if (alpha <= 0f && !up) { if (root != null && root.activeSelf) root.SetActive(false); return; }
        if (root == null) Build();
        if (!root.activeSelf) root.SetActive(true);
        group.alpha = alpha;
        float slide = (1f - alpha) * 60f, h;
        bool open = shown.State == "open", won = shown.State == "won" && shown.Win > 0;
        foreach (var x in new[] { head, secs, foot }) x.gameObject.SetActive(open);
        foreach (var x in new[] { winner, tally }) x.gameObject.SetActive(won);
        chose.gameObject.SetActive(!open);
        nobody.gameObject.SetActive(!open && !won);
        for (int k = 0; k < rows.Length; k++) rows[k].gameObject.SetActive(open && k < shown.Opts.Count);
        if (open) {
            h = 54f + Row * shown.Opts.Count + 44f;
            strip.GetComponent<Image>().color = Panel.Colour(Accent);
            Put(secs, Math.Max(0, shown.Left - (now - leftAt) / 1000).ToString(CultureInfo.InvariantCulture), W - 16f, 14f, 34f, 90f, 1);
            long most = Math.Max(1, shown.Votes);
            for (int k = 0; k < shown.Opts.Count; k++) {
                bar[k] += (Mathf.Clamp01(shown.Opts[k].Value / (float)most) - bar[k]) * step;
                bars[k].gameObject.SetActive(bar[k] > 0.005f);
                bars[k].sizeDelta = new Vector2((W - 24f) * bar[k], Row - 8f);
                Put(nums[k], (k + 1).ToString(CultureInfo.InvariantCulture), 14f, 9f, 30f, 30f, 0);
                Put(names[k], shown.Opts[k].Key, 46f, 10f, 28f, 290f, 0);
                Put(counts[k], shown.Opts[k].Value.ToString(CultureInfo.InvariantCulture), W - 38f, 9f, 30f, 60f, 1);
            }
            Put(head, "CHAT VOTE", 16f, 14f, 34f, 300f, 0);
            Put(foot, "TYPE THE NUMBER IN CHAT", W / 2f, 54f + Row * shown.Opts.Count + 6f, 24f, W - 32f, 2);
        } else {
            h = 150f;
            bool missed = won && did == shown.Id && !trying && !ok;
            strip.GetComponent<Image>().color = Panel.Colour(missed ? "808080" : won ? Yellow : Accent);
            Put(chose, won ? "CHAT CHOSE" : "CHAT VOTE", W / 2f, 14f, 30f, W - 32f, 2);
            if (won) {
                var o = shown.Opts[(int)shown.Win - 1];
                Put(winner, o.Key, W / 2f, 52f, 48f, W - 32f, 2);
                tally.color = Panel.Colour(missed ? "ffb000" : Soft);
                Put(tally, missed ? "NOT THIS TIME" : o.Value + " OF " + shown.Votes + (shown.Votes == 1 ? " VOTE" : " VOTES"), W / 2f, 112f, 26f, W - 32f, 2);
            } else Put(nobody, "NOBODY VOTED", W / 2f, 66f, 40f, W - 32f, 2);
        }
        box.anchoredPosition = new Vector2(X + W - 1360f + slide, -Y);
        box.sizeDelta = new Vector2(W, h);
    }

    // words at x, y from their panel's top left, no wider than most; align 0 left, 1 right, 2 centre of x
    static void Put(TMPro.TextMeshProUGUI t, string words, float x, float y, float size, float most, int align) {
        t.rectTransform.anchoredPosition = new Vector2(x, -y);
        if (t.text == words && t.fontSize <= size) return;       // as big as it was made before
        t.text = words;
        t.fontSize = size;
        float w = t.GetPreferredValues(words).x, now = w > most ? size * most / w : size;
        t.fontSize = now;
        var rt = t.rectTransform;
        rt.pivot = new Vector2(align == 1 ? 1f : align == 2 ? 0.5f : 0f, 1f);
        rt.sizeDelta = new Vector2(most + 4f, size * 1.1f);
    }

    static RectTransform Box(Transform on, string name, string rgb, float alpha, float x, float y, float w, float h) {
        var go = new GameObject(name);
        go.transform.SetParent(on, false);
        var im = go.AddComponent<Image>();
        im.raycastTarget = false;
        var c = Panel.Colour(rgb);
        c.a = alpha;
        im.color = c;
        var rt = im.rectTransform;
        rt.anchorMin = rt.anchorMax = rt.pivot = new Vector2(0f, 1f);
        rt.anchoredPosition = new Vector2(x, -y);
        rt.sizeDelta = new Vector2(w, h);
        return rt;
    }

    static TMPro.TextMeshProUGUI Words(Transform on, string name, string rgb, TMPro.TextAlignmentOptions align) {
        var go = new GameObject(name);
        go.transform.SetParent(on, false);
        var t = go.AddComponent<TMPro.TextMeshProUGUI>();
        t.raycastTarget = false;
        t.richText = false;
        t.enableWordWrapping = false;
        t.overflowMode = TMPro.TextOverflowModes.Overflow;
        t.alignment = align;
        Panel.Plain(t);
        t.color = Panel.Colour(rgb);
        t.fontStyle = TMPro.FontStyles.Bold;
        t.rectTransform.anchorMin = t.rectTransform.anchorMax = new Vector2(0f, 1f);
        return t;
    }

    void Build() {
        root = new GameObject("pad_chat");
        UnityEngine.Object.DontDestroyOnLoad(root);
        var canvas = root.AddComponent<Canvas>();
        canvas.renderMode = RenderMode.ScreenSpaceOverlay;
        canvas.sortingOrder = 30900;                             // over our panels and the names, under the captions
        var scaler = root.AddComponent<CanvasScaler>();
        scaler.uiScaleMode = CanvasScaler.ScaleMode.ScaleWithScreenSize;
        scaler.referenceResolution = new Vector2(1360f, 768f);
        scaler.screenMatchMode = CanvasScaler.ScreenMatchMode.Expand;
        group = root.AddComponent<CanvasGroup>();
        box = Box(root.transform, "vote", "0b0714", 0.86f, 0f, 0f, W, 150f);
        box.anchorMin = box.anchorMax = box.pivot = new Vector2(1f, 1f);         // the screen's top right, on any shape of it
        strip = Box(box, "strip", Accent, 1f, 0f, 0f, W, 5f);
        const TMPro.TextAlignmentOptions L = TMPro.TextAlignmentOptions.MidlineLeft, R = TMPro.TextAlignmentOptions.MidlineRight,
                                         C = TMPro.TextAlignmentOptions.Midline;
        head = Words(box, "head", White, L);
        secs = Words(box, "left", Yellow, R);
        foot = Words(box, "foot", Soft, C);
        chose = Words(box, "chose", Soft, C);
        winner = Words(box, "winner", White, C);
        tally = Words(box, "tally", Soft, C);
        nobody = Words(box, "nobody", White, C);
        for (int k = 0; k < rows.Length; k++) {
            rows[k] = Box(box, "row" + (k + 1), "2a2140", 0.9f, 12f, 54f + Row * k, W - 24f, Row - 8f);
            bars[k] = Box(rows[k], "bar", Accent, 0.85f, 0f, 0f, 0f, Row - 8f);
            nums[k] = Words(rows[k], "number", Yellow, L);
            names[k] = Words(rows[k], "name", White, L);
            counts[k] = Words(rows[k], "votes", White, R);
        }
        Loader.Log("chat: the vote is drawn on a " + Screen.width + "x" + Screen.height + " screen");
    }
}
}
