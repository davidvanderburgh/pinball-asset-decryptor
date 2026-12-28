// glue_ed.cs - PadModes on Evil Dead's framework (PAD-1418): the game class is `ed`
// (switches.game), its modes a List<Mode> (add_mode appends); every mode's handlers are found by
// name when it is made (CacheEventMethodsThisMode): sw_any(number, symbol, active) for every
// switch, evt_<name>(...) for callAll's broadcasts.  Return values are ignored and nothing stops
// a switch, so ours sees every hit.  The game does not broadcast a game's start or a ball's
// (machineMode calls its own modes directly): those are polled (PadRuntime.Track).
// addScore(amount, applyMux: false) adds the amount as it is.  audio.playVoice(key) plays a voice
// wav by its name (audioVoiceFiles.clips: key -> AudioClip, from the assets' voice folders).
using System;
using System.Collections;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Reflection;
using UnityEngine;

namespace PadModes {

public class Hook : Mode {
    public Hook(ed g) : base(9001, "PAD custom modes", "system") { game = g; }

    public void sw_any(int sw, string name, bool state) {
        try { if (state) Loader.Runtime.OnSwitch(sw); } catch (Exception e) { Loader.Log("sw_any: " + e); }
    }

    public void evt_ball_ending_mode() {
        try { Loader.Runtime.OnBallEnd("the ball ended"); } catch (Exception e) { Loader.Log("evt_ball_ending_mode: " + e); }
    }
}

public static class Glue {

    // PAD-2369: one of the game's light shows, once -> whether it still plays, and what stops it.  The game keeps its
    // lists private; a mode of its own that holds the light shows off (its suppressors) holds off this one too.
    static object ShowField(string n) { return typeof(lightshow).GetField(n, BindingFlags.Static | BindingFlags.NonPublic | BindingFlags.Public).GetValue(null); }
    public static Func<bool> ShowPlay(string name, out Action stop) {
        var all = (IDictionary)ShowField("shows");
        if (!all.Contains(name)) throw new Exception("the game has no light show of that name");
        var s = all[name];
        lightshow.play(name);
        stop = () => lightshow.stop(name);
        return () => ((IList)ShowField("activeList")).Contains(s);
    }

    // ---- PAD-1675: what a video mode needs from the game (PadVideo.cs) ----
    static bool lowerWas;
    public static bool FlippersOff() { lowerWas = G.lowerPF != null && G.lowerPF.lowerPFActive; G.autoactions.disable_flippers(); return true; }
    public static void FlippersOn() { G.autoactions.enable_flippers(); if (lowerWas) G.autoactions.enable_lower_flipper(); }
    public static void FlippersKeepOff() { }
    public static List<string> CoilNames() { return coilControl.coils != null ? coilControl.coils.Keys.ToList() : new List<string>(); }
    // PAD-2373: a remote button, as the game's loop takes a switch from the board
    // (cabinet buttons are asked for a second time: the "state" answer comes from here too, as the board
    // would truthfully say the switch is up)
    public static void SetSwitch(int n, bool on) {
        var m = warden.switchMakeString(n, on); G.processMessage(m.Item1, m.Item2);
        if (!on) return;
        warden.keystates[n] = 1; G.processMessage("state", n);
    }
    public static bool SwitchHeld(int n) { return switches.getState(n); }
    // the game's own hold: a mode in its ball search's suppressor list (its video mode does the same)
    public static void SearchPause(bool on) {
        try {
            if (hook == null || G.ballsearch == null) return;
            G.ballsearch.removeSearchSuppressor(hook);
            if (on) G.ballsearch.addSearchSuppressor(hook);
        } catch (Exception) { }
    }
    // PAD-2164: inactivity: the game's own global timer hold (logic.addGlobalTimerHold: every mode's seconds wait, as
    // the game's own holds do), and its timer-like delays (IdlePause.TimerLike) wait with their ticks kept
    static readonly Dictionary<Delayed, int> idleHeld = new Dictionary<Delayed, int>();
    static bool idleHold;
    public static string TimersHold(bool on) {
        var l = delaySystem.delays;
        if (on) {
            idleHeld.Clear();
            if (G != null && G.logic != null && hook != null) { G.logic.addGlobalTimerHold(hook); idleHold = true; }
            if (l != null) foreach (var d in l.ToArray()) if (d != null && IdlePause.TimerLike(d.Name)) { idleHeld[d] = d.timeInTicks; d.timeInTicks = int.MaxValue / 2; }
            return (idleHold ? "the game's timer hold, " : "") + idleHeld.Count + " of its timed delays" +
                   (idleHeld.Count > 0 ? ": " + string.Join(", ", idleHeld.Keys.Select(d => d.Name).Distinct().ToArray()) : "");
        }
        if (idleHold && G != null && G.logic != null) G.logic.removeGlobalTimerHold(hook);
        idleHold = false;
        int n = 0;
        foreach (var kv in idleHeld) if (l != null && l.Contains(kv.Key)) { kv.Key.timeInTicks = kv.Value; n++; }
        idleHeld.Clear();
        return "the game's timer hold, " + n + " of its timed delays";
    }
    public const string Framework = "evil_dead";
    static Hook hook;
    static List<Sw> sw;
    static Dictionary<string, string> paths;

    internal static ed G { get { return switches.game; } }

    // ---- PAD-2368: the game's own modes, changed (PadStock.cs)
    static Detour stockScore;
    public static void StockHooks() {
        if (PadStock.AnyScores) stockScore = PadStock.Hook(typeof(ed), "addScore", new[] { typeof(int), typeof(bool) }, "StockScore");
        PadStock.OffByMethod();
    }
    static long StockScore(ed self, int amount, bool applyMux) {
        int to = PadStock.AwardInt(PadStock.Caller(), amount); long r = 0;
        stockScore.Call(() => r = self.addScore(to, applyMux));
        return r;
    }

    public static bool Ready() { return G != null && G.modes != null && G.modes.Count > 0 && loaderCheck.loadProgress >= 10; }

    public static bool Ensure(PadRuntime r) {
        var g = G;
        if (hook == null) hook = new Hook(g);
        if (g.modes.Contains(hook)) return false;
        g.add_mode(hook);
        return true;
    }

    // PAD-2042: Evil Dead starts a mode as it is made (its constructor): no one call to hold
    public static string Place(PadRuntime r) { throw new Exception("this game starts its modes in their own code"); }

    public static int ModeCount() { return G.modes.Count; }

    static int savesSeen;

    public static void Poll(PadRuntime r) {
        var g = G;
        r.Track(g.gameActive, g.current_player_number, g.ball, g.tiltmode != null && g.tiltmode.tilted);
        // no ball-saved event: troughMode.checkForSaves counts each save it serves
        int saves = g.trough != null ? g.trough.savingBallCount : 0;
        if (saves > savesSeen && g.gameActive) r.GameEvent("ball_saved");
        savesSeen = saves;
        if (pendingBalls > 0 && (!g.gameActive || g.ball == 0)) pendingBalls = 0;
        if (pendingBalls > 0 && g.trough != null && g.trough.launch_lifecycle == 0) {
            int n = pendingBalls;
            pendingBalls = 0;
            Loader.Log("the trough's load finished: " + Launch(n));
        }
    }

    // ---- lamps, coils, balls (PAD-1424)
    // warden's named LEDs: last write wins (no layer), so the core sets ours four times a second;
    // led_disable_name gives a lamp back to the lampshow under it.
    static Dictionary<string, string> lampNames;

    static string LampName(string l) {
        if (lampNames == null) {
            lampNames = new Dictionary<string, string>();
            foreach (var n in Lamps()) lampNames[PadRuntime.Tok(n)] = n;
        }
        string n2;
        return lampNames.TryGetValue(PadRuntime.Tok(l), out n2) ? n2 : null;
    }

    public static bool LampSet(string l, Color32 c) {
        string n = LampName(l);
        if (n == null) return false;
        warden.led_color(n, c.r, c.g, c.b);
        return true;
    }

    public static void LampRelease(string l) { string n = LampName(l); if (n != null) warden.led_disable_name(n); }

    static coil CoilOf(string c) {
        string t = PadRuntime.Tok(c);
        foreach (var kv in coilControl.coils) if (PadRuntime.Tok(kv.Key) == t) return kv.Value;
        return null;
    }

    public static string CoilPulse(string c, int ms) {
        var k = CoilOf(c);
        if (k == null) return null;
        // its own pulse is the service menu's (pulse(-1)); an asked time is held to the menu's 50 ms top
        k.pulse(ms > 0 ? Math.Min(ms, 50) : -1);
        return ms > 0 ? "pulse " + Math.Min(ms, 50) + " ms" : "pulse, its own";
    }

    public static string CoilHold(string c, int power) {
        var k = CoilOf(c);
        if (k == null) return null;
        k.manualPWM((byte)(power * 100 / 32));
        return "manualPWM " + (power * 100 / 32) + "%";
    }

    public static void CoilRelease(string c) { var k = CoilOf(c); if (k != null) k.disable(); }

    // the trough's own multiball calls: more balls for one that runs, else one of ours.  Asked while
    // the trough is still loading a ball (launch_lifecycle not 0), the extra one never came out in the
    // rig: the request waits for the load to finish (Poll)
    static int pendingBalls;

    public static string AddBalls(int n) {
        if (G.trough.launch_lifecycle != 0) { pendingBalls += n; return "waiting for the trough's load to finish (" + pendingBalls + " ball(s))"; }
        return Launch(n);
    }

    static string Launch(int n) {
        var t = G.trough;
        if (t.multiballActive) return "trough.incMultiballFromTrough: " + t.incMultiballFromTrough(hook, n) + " added";
        t.createMultiballMode(hook, n, 100, remain => remain <= 1);
        return "trough.createMultiballMode(" + n + ")";
    }

    public static string BallSave(int secs, int balls) {
        if (balls > 1) { G.ballsavemode.startMBsave(secs); return "startMBsave " + secs + " s"; }
        return "start_standard_save " + secs + " s: " + G.ballsavemode.start_standard_save(secs);
    }

    public static void BallSaveOff(int secs) { if (G.ballsavemode.standardSaveActive) G.ballsavemode.disable_saves(); }

    // PAD-2496: the seconds left of the game's own ball save (0: none runs), and that time set (0 ends it)
    static readonly System.Reflection.FieldInfo saveFrames = typeof(ballsaveMode).GetField("saveFrameCounter",
        System.Reflection.BindingFlags.NonPublic | System.Reflection.BindingFlags.Instance);
    public static double BallSaveLeft() {        // it counts 50 a second, its hidden grace on top
        var b = G.ballsavemode;
        return b == null || !b.standardSaveActive ? 0.0 : Math.Max(0.0, ((int)saveFrames.GetValue(b) - (int)G.lightGapGrace * 50) / 50.0);
    }
    public static void BallSaveSet(double secs) {
        if (secs > 0) G.ballsavemode.start_standard_save(secs);
        else if (G.ballsavemode.standardSaveActive) G.ballsavemode.disable_saves();
    }

    // ---- balls and game modes (PAD-1424 start rules)
    static global::Player Up() {
        if (!HasPlayers()) return null;
        int i = G.getCurrentPlayerIndex();
        return i >= 0 && i < G.players.Count ? G.players[i] : null;
    }
    public static int BallsPerGame() { return G.balls_per_game; }
    // PAD-2132: practice mode - this ball is the player's last; the game's own count back at the game's end
    static int bpgWas = -1;
    public static string LastBall() {
        if (!HasPlayers()) return null;
        if (bpgWas < 0) bpgWas = G.balls_per_game;
        G.balls_per_game = Math.Max(1, G.ball);
        return "balls per game " + bpgWas + " -> " + G.balls_per_game;
    }
    public static void LastBallUndo() { if (bpgWas >= 0) G.balls_per_game = bpgWas; bpgWas = -1; }
    public static int Ball() { return HasPlayers() ? G.ball : 0; }
    public static int Player() { return HasPlayers() ? G.getCurrentPlayerIndex() : 0; }
    public static void NoExtra() { var p = Up(); if (p != null) p.extra_balls = 0; }      // PAD-2367
    public static int ExtraBallsLeft() { var p = Up(); return p == null ? 0 : p.extra_balls; }
    public static int ExtraBallsAwarded() { var p = Up(); return p == null ? -1 : p.extra_balls; }
    public static int BallsInPlay() { return HasPlayers() && G.trough != null ? G.trough.activeBalls : -1; }

    // a game mode runs while it is in the list and started (ended ones wait there to be removed)
    public static List<string> RunningModes() {
        var o = new List<string>();
        foreach (var m in G.modes)
            if (m != null && m != hook && m.modeStarted) {
                o.Add(m.GetType().Name);
                if (!string.IsNullOrEmpty(m.Name)) o.Add(m.Name);
            }
        return o;
    }

    public static List<Sw> Switches() {
        if (sw != null && sw.Count > 0) return sw;
        sw = new List<Sw>();
        if (switches.switchKeyNum == null) return sw;
        foreach (var kv in switches.switchKeyNum.OrderBy(kv => kv.Value)) {
            if (Placeholder(kv.Key)) continue;
            string label = switches.switch_labels != null && switches.switch_labels.ContainsKey(kv.Key)
                ? Convert.ToString(switches.switch_labels[kv.Key]) : kv.Key;
            sw.Add(new Sw(kv.Key, kv.Value, label));
        }
        return sw;
    }

    // "unused...", or a slot the game left its default name ("switch_0", "Switch_8", "_no_switch_31")
    static bool Placeholder(string sym) {
        if (string.IsNullOrEmpty(sym) || sym.StartsWith("unused", StringComparison.OrdinalIgnoreCase) ||
            sym.StartsWith("_no_switch")) return true;
        if (!sym.StartsWith("switch_", StringComparison.OrdinalIgnoreCase)) return false;
        int n;
        return int.TryParse(sym.Substring(7), out n);
    }

    public static string SwitchName(int n) {
        foreach (var s in Switches()) if (s.Num == n) return s.Sym;
        return "#" + n;
    }

    // ---- the champions' photos (PAD-2466): the game's own high scores, the players' last scores, whether its attract
    // or its initials entry is up, the letters put in so far and the names it gives when none are
    public static readonly string[] HouseNames = { "ASH", "CHERYL", "SCOTT", "SHELLY", "LINDA", "ED", "ANNIE" };
    static readonly FieldInfo typedIn = typeof(highscoreMode).GetField("initials", BindingFlags.Instance | BindingFlags.NonPublic | BindingFlags.Public);
    public static bool HighScores(List<KeyValuePair<string, long>> into) {
        if (highscoreHandler.highScoreTable == null) return false;
        foreach (var s in highscoreHandler.highScoreTable) into.Add(new KeyValuePair<string, long>(s.playerName, s.theScore));
        return true;
    }
    public static List<long> FinalScores() { return HasPlayers() ? G.players.Select(p => (long)p.score).ToList() : new List<long>(); }
    public static bool AttractUp() { var g = G; return g != null && g.attractmode != null && g.attractmode.modeStarted; }
    public static bool EntryUp() { var g = G; return g != null && g.highscoreMode != null && g.highscoreMode.modeStarted; }
    public static string Typed() {
        var a = typedIn == null ? null : typedIn.GetValue(G.highscoreMode) as string[];
        return a == null ? "" : string.Concat(a);
    }

    public static bool HasPlayers() { var g = G; return g != null && g.players != null && g.players.Count > 0; }
    // PAD-2137: the players in the game (co-op's team score and banner)
    public static int NumPlayers() { return HasPlayers() ? G.players.Count : 0; }
    public static long PlayerScore() { return HasPlayers() ? G.getPlayerScore(G.getCurrentPlayer()) : 0; }
    public static void Award(long ask) { G.addScore((int)Math.Min(ask, int.MaxValue), false); }
    public static string ScoreNote() { return "addScore(amount, applyMux: false)"; }

    public static Dictionary<string, string> Voices() {
        var d = new Dictionary<string, string>();
        var c = audioVoiceFiles.clips;
        if (c == null) return d;
        if (paths == null) paths = WavPaths();
        foreach (var k in c.Keys) {
            string key = Convert.ToString(k), p;
            if (string.IsNullOrEmpty(key)) continue;
            d[key] = paths.TryGetValue(key, out p) ? p : key;
        }
        return d;
    }

    static Dictionary<string, string> WavPaths() {
        var d = new Dictionary<string, string>();
        try {
            string root = Path.GetFullPath(Path.Combine(Application.dataPath, "..", "..", "assets"));
            if (!Directory.Exists(root)) return d;
            foreach (var f in Directory.GetFiles(root, "*.wav", SearchOption.AllDirectories)) {
                string key = Path.GetFileNameWithoutExtension(f);
                if (!d.ContainsKey(key)) d[key] = "assets/" + f.Substring(root.Length + 1).Replace('\\', '/');
            }
        } catch (Exception e) { Loader.Log("wav paths: " + e.Message); }
        return d;
    }

    public static string Voice(string name, out string how) {
        var c = audioVoiceFiles.clips;
        var clip = c != null && c.ContainsKey(name) ? c[name] as AudioClip : null;
        if (clip == null) { how = null; return null; }
        float t = audio.playVoice(name);
        how = "(" + clip.name + ", " + clip.length.ToString("0.00") + " s) played with audio.playVoice (" + t.ToString("0.00") + ")";
        return clip.name;
    }

    // PAD-2367: a coil's number on the board, and the depth of the game's own dip under callouts (its setting stays)
    public static int CoilNumber(string c) { var k = CoilOf(c); return k == null ? -1 : k.getIndex(); }
    static float dipWas = -1f;
    public static void Duck(float keep) {
        var sm = soundMaster.Instance;
        if (sm == null) return;
        if (keep >= 0f) { if (dipWas < 0f) dipWas = sm.musicDuckScaler; sm.musicDuckScaler = keep; }
        else if (dipWas >= 0f) { sm.musicDuckScaler = dipWas; dipWas = -1f; }
    }

    // PAD-2488, quiet hours: the game's master volume as it is now (0 to 20), how loud that is,
    // and the one method every message to the board goes through
    public static float QuietVolume() { return G == null ? -1f : (float)G.volume; }
    public static float QuietCurve(float v) { return v; }
    public static MethodInfo QuietSend() { return typeof(warden).GetMethod("warden_send", new[] { typeof(byte[]) }); }
    public static void QuietPass(byte[] cmd) { warden.warden_send(cmd); }
    public static int QuietFires(byte[] cmd) { return PadQuiet.WardenFires(cmd); }

    public static AudioSource VoiceChannel() { return audio.getVoiceChannel(); }

    // PAD-2138: the game's colour writes to its LED boards, remapped for the operator's Color Blind row (warden's
    // four colour senders, Unity's main thread).
    static readonly Dictionary<string, Detour> ac = new Dictionary<string, Detour>();
    public static string AccessHook() {
        Type B = typeof(byte);
        var got = new List<string>();
        Ac(got, "led_color_out", "AcSet", B, B, B, B);
        Ac(got, "blink_light_out", "AcBlink", B, B, B, B, B);
        Ac(got, "pulse_light_out", "AcPulse", B, B, B, B, B);
        Ac(got, "set_all_leds", "AcAll", B, B, B);
        return PadAccess.Got(got);
    }
    static void Ac(List<string> got, string name, string ours, params Type[] args) {
        var d = PadAccess.Hook(typeof(warden), name, args, ours, got);
        if (d != null) ac[name] = d;
    }
    static void AcSet(byte w, byte r, byte g, byte b) { PadAccess.Colour(w, ref r, ref g, ref b); PadAccess.Pass(ac["led_color_out"], () => warden.led_color_out(w, r, g, b)); }
    static void AcBlink(byte w, byte r, byte g, byte b, byte sp) { PadAccess.Colour(w, ref r, ref g, ref b); PadAccess.Pass(ac["blink_light_out"], () => warden.blink_light_out(w, r, g, b, sp)); }
    static void AcPulse(byte w, byte r, byte g, byte b, byte n) { PadAccess.Colour(w, ref r, ref g, ref b); PadAccess.Pass(ac["pulse_light_out"], () => warden.pulse_light_out(w, r, g, b, n)); }
    static void AcAll(byte r, byte g, byte b) { PadAccess.Colour("all", ref r, ref g, ref b); PadAccess.Pass(ac["set_all_leds"], () => warden.set_all_leds(r, g, b)); }
    public static List<AudioSource> MusicSources() {
        var sm = soundMaster.Instance;
        return sm != null && sm.music_channel != null ? new List<AudioSource>(sm.music_channel) : new List<AudioSource>();
    }

    public static List<string> Lamps() {
        var l = new List<string>();
        var f = typeof(LightConfig).GetField("lightList", BindingFlags.Static | BindingFlags.NonPublic | BindingFlags.Public);
        var d = f == null ? null : f.GetValue(null) as IDictionary;
        if (d != null) foreach (var k in d.Keys) l.Add(Convert.ToString(k));
        l.Sort(StringComparer.Ordinal);
        return l;
    }

    public static List<string> GameModes() {
        return G.modes.Where(m => m != null && m != hook).Select(m => m.Name ?? m.GetType().Name).ToList();
    }

    public static List<string> ModeClasses() {
        return G.modes.Where(m => m != null && m != hook).Select(m => m.GetType().Name).Distinct().OrderBy(x => x).ToList();
    }

    public static List<string> ScoreTags() { return new List<string>(); }
    public static List<string> ModeTags() { return new List<string>(); }
    // ---- PAD-2580: what chat's vote needs from the game (PadChat.cs) ----
    // its multipliers are put aside for the call: it works out a boosted number to show while there are any
    public static void ChatPoints(long points) {
        var x = G.muxes;
        G.muxes = new List<mux>();
        try {
            while (points != 0) {
                int n = (int)Math.Max(-2000000000L, Math.Min(2000000000L, points));
                G.addScore(n, false);
                points -= n;
            }
        } finally { G.muxes = x; }
    }

    public static bool ChatExtraOk() {
        var p = Up();
        return p != null && !G.tournamentMode && !G.logic.wizardTokenModeActive && p.extra_balls < G.maximumExtraBallCount;
    }
    public static bool ChatExtra() {
        var p = Up();
        int was = p.extra_balls;
        p.extra_ball_lit++;                                      // collectExtraBall takes a lit one
        G.machinemode.collectExtraBall(true);
        return p.extra_balls > was;
    }

    // the game's own crossed flippers, Linda's: not while she has them
    public static bool ChatCross(bool on, bool playing) {
        if (on && G.ballsavemode.lindaReverseFlippers) return false;
        if (on) G.autoactions.swapsLeftRightButtons();
        else {
            if (G.ballsavemode.lindaReverseFlippers) return true;      // hers now: her time gives them back
            G.autoactions.disable_flippers();
            if (!playing) return true;
            G.autoactions.enable_flippers();
        }
        if (G.lowerPF != null && G.lowerPF.lowerPFActive) G.autoactions.enable_lower_flipper();
        return true;
    }

    // the most light its lamps may give, down to none and back
    static float chatBright = -1f;
    public static void ChatLights() { }
    public static bool ChatLightsOk() { return warden.maxBrightness > 0f; }
    public static MethodInfo ChatSend() { return QuietSend(); }
    public static void ChatPass(byte[] cmd) { warden.warden_send(cmd); }
    public static byte[] ChatBlack(byte lamp, bool over) { return null; }       // the brightness does it
    public static bool ChatDark(bool on) {
        if (on) {
            if (chatBright >= 0f || warden.maxBrightness <= 0f) return false;
            chatBright = warden.maxBrightness;
            warden.changeMaxBrightness(-chatBright);
        } else if (chatBright >= 0f) {
            warden.changeMaxBrightness(chatBright - warden.maxBrightness);
            chatBright = -1f;
        }
        return true;
    }
}
}
