// glue_scooby.cs - PadModes on Scooby-Doo's framework (PAD-1417): Machine, Modes.add_mode,
// int[] messages (Messages.offset_message / offset_data), Switches.get_switch_name, Callouts
// (static string fields -> Resources paths) and Machine.enqueue_callout, Game.score_points
// (x10, rounded to 100; one *mode* tag or it logs an error: "base", plus "bonus" for a flat award).
using System;
using System.Collections.Generic;
using System.Linq;
using System.Reflection;
using UnityEngine;

namespace PadModes {

public class Hook : Mode {
    public Hook(Machine m) : base(m) {
        name = "PAD custom modes";
        mode = PadRuntime.ModeId;
    }

    public override int init() { return 0; }
    public override int update() { return 0; }

    public override int process_message(int[] msg) {
        try {
            var r = Loader.Runtime;
            int what = msg[Messages.offset_message], data = msg[Messages.offset_data];
            if (what == Messages.switch_active) r.OnSwitch(data);
            else if (what == Messages.new_game_started) r.OnNewGame();
            else if (what == Messages.ball_start) r.OnBallStart();
            else if (what == Messages.end_of_ball) r.OnBallEnd("the ball ended");
            else if (what == Messages.tilt) r.OnBallEnd("tilt");
            else if (what == Messages.ball_saved) r.GameEvent("ball_saved");
            else if (what == Messages.mode_started && data == Modes.attract_mode) r.OnGameEnd();
        } catch (Exception e) { Loader.Log("process_message: " + e); }
        return 0;
    }
}

public static class Glue {

    // PAD-2369: one of the game's light shows, once -> whether it still plays, and what stops it (the game plays one at a time)
    public static Func<bool> ShowPlay(string name, out Action stop) {
        var g = Mode.machine;
        g.play_lightshow(name);
        var c = g.lightshow_coroutine_ptr;
        stop = g.stop_lightshow;
        return () => c != null && g.lightshow_coroutine_ptr == c;
    }

    // ---- PAD-1675: what a video mode needs from the game (PadVideo.cs) ----
    static Warden.Flipper_States flipWas = Warden.Flipper_States.ENABLED;
    // the flippers off through the game's own call (its board's rules cleared); true when they went off
    public static bool FlippersOff() { flipWas = Warden.flipper_state; Warden.disable_flippers(); return true; }
    // back as they were: the game's own enable (all, or the lower pair)
    public static void FlippersOn() {
        if (flipWas == Warden.Flipper_States.ENABLED) Warden.enable_flippers();
        else if (flipWas == Warden.Flipper_States.LOWER) Warden.enable_only_lower_flippers();
    }
    // PAD-1675: every coil of the game by name (a play's kick when the game asked for none)
    public static List<string> CoilNames() { CoilNum(""); return coilNums.Keys.ToList(); }
    public static void FlippersKeepOff() { if (Warden.flipper_state != Warden.Flipper_States.DISABLED) Warden.disable_flippers(); }
    // a switch's level as the game keeps it (Switches.active, set by the board's switch messages)
    // PAD-2373: a remote button, as the board's reader sets a switch
    public static void SetSwitch(int n, bool on) { global::Switches.set_switch(n, on); }
    public static bool SwitchHeld(int n) { var a = global::Switches.active; return a != null && n >= 0 && n < a.Count && a[n]; }
    // the game's ball search held off (Base_mode's own disable_ball_search, mode 9), and given back as it was
    static System.Reflection.FieldInfo searchField;
    static bool searchMine, searchWas;
    public static void SearchPause(bool on) {
        try {
            var b = Modes.modes.Values.FirstOrDefault(x => x != null && x.GetType().Name == "Base_mode");
            if (b == null) return;
            if (searchField == null) searchField = b.GetType().GetField("disable_ball_search", BindingFlags.NonPublic | BindingFlags.Instance);
            if (searchField == null) return;
            if (on) { if (!searchMine) { searchWas = (bool)searchField.GetValue(b); searchMine = true; } searchField.SetValue(b, true); }
            else if (searchMine) { searchField.SetValue(b, searchWas); searchMine = false; }
        } catch (Exception) { }
    }
    // PAD-2164: inactivity: every running Timer of the game paused (its own Pause, the time left kept), and only
    // those still paused let go (the game's own pauses and resumes stand)
    static readonly List<global::Timer> idleHeld = new List<global::Timer>();
    public static string TimersHold(bool on) {
        var l = global::Timers.timerList;
        if (on) {
            idleHeld.Clear();
            if (l != null) foreach (var t in l.ToArray()) if (t != null && !t.isPaused && t.isNotEnded) { t.Pause(); idleHeld.Add(t); }
            return idleHeld.Count + " of the game's timers";
        }
        int n = 0;
        foreach (var t in idleHeld) if (t.isPaused && l != null && l.Contains(t)) { t.Resume(); n++; }
        idleHeld.Clear();
        return n + " of the game's timers";
    }
    public const string Framework = "scooby";
    static Hook hook;
    static List<Sw> sw;
    static Dictionary<string, string> callouts;
    public static readonly string[] Tags = { "base", "bonus" };

    // ---- PAD-2368: the game's own modes, changed (PadStock.cs)
    static Detour stockScore, stockAudit;
    static readonly Type[] hitArgs = { typeof(int[]) };
    public static void StockHooks() {
        if (PadStock.AnyScores) {
            var args = new[] { typeof(long), typeof(string[]) };
            stockScore = PadStock.Hook(typeof(Mode), "score_points", args, "StockScore");
            stockAudit = PadStock.Hook(typeof(Mode), "audit_points", args, "StockAudit");
        }
        PadStock.OffByHandler("process_message", hitArgs, "StockHit");
    }
    static long StockScore(Mode self, long points, string[] tags) {
        long to = PadStock.Award(self.GetType().Name, points), r = 0;
        stockScore.Call(() => r = self.score_points(to, tags));
        return r;
    }
    static long StockAudit(Mode self, long points, string[] tags) {
        long to = PadStock.Award(self.GetType().Name, points), r = 0;
        stockAudit.Call(() => r = self.audit_points(to, tags));
        return r;
    }
    static int StockHit(Mode self, int[] msg) {
        int r = 0;
        bool hit = msg != null && msg.Length > Messages.offset_data && msg[Messages.offset_message] == Messages.switch_active;
        PadStock.Dispatch(self, "process_message", hitArgs, hit ? SwitchName(msg[Messages.offset_data]) : null,
                          () => r = self.process_message(msg));
        return r;
    }

    public static bool Ready() { return Machine.modes_loaded; }

    public static bool Ensure(PadRuntime r) {
        if (hook != null) return false;
        hook = new Hook(Modes.machine);
        Modes.add_mode(hook);
        return true;
    }

    // ---- PAD-2042: in the place of the game's modes.  Every start of one of the game's modes is a
    // start_mode message (data: the mode's id) put on the queue by Machine.append_message, or at its
    // front by Machine.prepend_message (the Skillshot of the balls after the first).
    static Detour placeAppend, placePrepend;
    public static string Place(PadRuntime r) {
        var args = new[] { typeof(int), typeof(int), typeof(int), typeof(int) };
        if (placeAppend == null)
            placeAppend = new Detour(typeof(Machine).GetMethod("append_message", args),
                                     typeof(Glue).GetMethod("PlaceAppend", BindingFlags.Static | BindingFlags.NonPublic));
        if (placePrepend == null)
            placePrepend = new Detour(typeof(Machine).GetMethod("prepend_message", args),
                                      typeof(Glue).GetMethod("PlacePrepend", BindingFlags.Static | BindingFlags.NonPublic));
        placeArmed = true;
        PlaceStarts(r);
        return placeAppend.Name + " and " + placePrepend.Name + " are looked at first";
    }
    static void PlaceAppend(Machine self, int sender, int target, int message, int data) {
        Action go = () => placeAppend.Call(() => self.append_message(sender, target, message, data));
        if (!PlaceHeld(message, data, go)) go();
    }
    static void PlacePrepend(Machine self, int sender, int target, int message, int data) {
        Action go = () => placePrepend.Call(() => self.prepend_message(sender, target, message, data));
        if (!PlaceHeld(message, data, go)) go();
    }
    static bool PlaceHeld(int message, int data, Action go) {
        try {
            Mode m;
            var r = Loader.Runtime;
            return message == Messages.start_mode && r != null && Modes.modes.TryGetValue(data, out m) && m != null
                && !m.active && m.mode != PadRuntime.ModeId && StartHook(m.GetType()) == null && r.PlaceHold(new[] { m.name, m.GetType().Name }, go);
        } catch (Exception e) { Loader.Log("in the place of the game's modes: " + e.Message); return false; }
    }

    // Some modes start themselves with no start_mode message (Skillshot at each ball_start), so each
    // game mode something takes the place of also has its own start() looked at first.
    static readonly Dictionary<Type, Detour> placeStarts = new Dictionary<Type, Detour>();
    static int placeStartsAt = -1;
    static bool placeArmed;
    static void PlaceStarts(PadRuntime r) {
        if (Modes.modes == null || Modes.modes.Count == placeStartsAt) return;
        placeStartsAt = Modes.modes.Count;
        foreach (var m in Modes.modes.Values.ToList()) {
            if (m == null || m.mode == PadRuntime.ModeId || !r.PlaceClaims(new[] { m.name, m.GetType().Name })) continue;
            var t = m.GetType();
            var st = t.GetMethod("start", BindingFlags.Instance | BindingFlags.Public | BindingFlags.DeclaredOnly, null, Type.EmptyTypes, null);
            if (st == null || placeStarts.ContainsKey(t)) continue;   // no start of its own: its start_mode message is looked at
            try {
                placeStarts[t] = new Detour(st, typeof(Glue).GetMethod("PlaceStart", BindingFlags.Static | BindingFlags.NonPublic));
                Loader.Log("in the place of the game's modes: " + placeStarts[t].Name + " is looked at first");
            } catch (Exception e) { Loader.Log("in the place of the game's modes: " + t.Name + ".start: " + e.Message); }
        }
    }
    static Detour StartHook(Type t) {
        for (; t != null && t != typeof(Mode); t = t.BaseType) { Detour d; if (placeStarts.TryGetValue(t, out d)) return d; }
        return null;
    }
    static int PlaceStart(Mode self) {
        var d = StartHook(self.GetType());
        int ret = 0;
        Action go = () => {
            if (self.active) return;
            d.Call(() => ret = self.start());
            // the Skillshot waits for a plunge, and a drain before one gives the ball back: started late,
            // with the ball long in play, it counts as plunged, so the ball can still end
            var ss = self as Skillshot_mode;
            if (ss != null && BPlayer.PlaceLate && !ss.locked_in) { ss.locked_in = true; Loader.Log("the game's SKILLSHOT started late: the ball counts as plunged"); }
        };
        try {
            var r = Loader.Runtime;
            if (!self.active && r != null && r.PlaceHold(new[] { self.name, self.GetType().Name }, go)) return 0;
        } catch (Exception e) { Loader.Log("in the place of the game's modes: " + e.Message); }
        go();
        return ret;
    }

    public static int ModeCount() { return Modes.modes.Count; }
    public static void Poll(PadRuntime r) { if (placeArmed) PlaceStarts(r); }

    public static List<Sw> Switches() {
        if (sw != null || global::Switches.name == null) return sw ?? new List<Sw>();
        sw = new List<Sw>();
        for (int i = 0; i < global::Switches.name.Count; i++) {
            string label = global::Switches.name[i], sym = null;
            if (string.IsNullOrEmpty(label) || label.StartsWith("UNUSED")) continue;
            try { sym = global::Switches.get_switch_name(i); } catch (Exception) { }
            if (!string.IsNullOrEmpty(sym)) sw.Add(new Sw(sym, i, label));
        }
        return sw;
    }

    public static string SwitchName(int n) {
        try { return global::Switches.get_switch_name(n); } catch (Exception) { return "#" + n; }
    }

    public static bool HasPlayers() {
        Game g = Mode.machine.game;
        return g != null && g.players != null && g.players.Count > 0;
    }

    // ---- balls and game modes (PAD-1424 start rules)
    // PAD-2137: the players in the game (co-op's team score and banner)
    public static int NumPlayers() { return HasPlayers() ? Mode.machine.game.players.Count : 0; }
    static Player Up() { return HasPlayers() ? Mode.machine.game.player() : null; }
    public static int BallsPerGame() { return (int)Mode.machine.settings.balls_per_game.current_value; }
    // no ball number of its own: balls_remaining counts down at each ball's end (not an extra ball's)
    public static int Ball() { var p = Up(); return p == null ? 0 : (int)(BallsPerGame() - p.balls_remaining + 1); }
    // PAD-2132: practice mode - this ball is the player's last (the player's balls left, the game's own count)
    public static string LastBall() { var p = Up(); if (p == null) return null; p.balls_remaining = 1; return "balls left 1"; }
    public static void LastBallUndo() { }
    public static int Player() { return HasPlayers() ? Mode.machine.game.current_player : 0; }
    public static void NoExtra() { var p = Up(); if (p != null) p.extra_ball = 0; }      // PAD-2367
    public static int ExtraBallsLeft() { var p = Up(); return p == null ? 0 : p.extra_ball; }
    public static int ExtraBallsAwarded() { var p = Up(); return p == null ? -1 : p.extra_ball; }
    public static int BallsInPlay() { return HasPlayers() ? Mode.machine.game.balls_in_play : -1; }

    public static List<string> RunningModes() {
        var o = new List<string>();
        foreach (var m in Modes.modes.Values)
            if (m != null && m.active && m.mode != PadRuntime.ModeId) {
                o.Add(m.GetType().Name);
                if (!string.IsNullOrEmpty(m.name)) o.Add(m.name);
            }
        return o;
    }

    // ---- lamps, coils, balls (PAD-1424)
    // Lamps on the LED controller's overlay layer (the game's lightshows use it too, and clear it
    // when one stops: the core sets ours again four times a second); black on the overlay hands
    // the lamp back to the game's base layer.
    static Dictionary<string, int> lampNums, coilNums;

    static int LampNum(string l) {
        if (lampNums == null) {
            lampNums = new Dictionary<string, int>();
            if (Lights.light_names != null)
                foreach (var kv in Lights.light_names) lampNums[PadRuntime.Tok(kv.Value)] = kv.Key;
        }
        int n;
        return lampNums.TryGetValue(PadRuntime.Tok(l), out n) ? n : -1;
    }

    public static bool LampSet(string l, Color32 c) {
        int n = LampNum(l);
        if (n < 0) return false;
        Warden.set_led_full_color((byte)n, c.r, c.g, c.b, true);
        return true;
    }

    public static void LampRelease(string l) {
        int n = LampNum(l);
        if (n >= 0) Warden.set_led((byte)n, Lights.black, true);
    }

    static int CoilNum(string c) {
        if (coilNums == null) {
            coilNums = new Dictionary<string, int>();
            foreach (var f in typeof(global::Coils).GetFields(BindingFlags.Static | BindingFlags.Public))
                if (f.IsLiteral && (f.FieldType == typeof(byte) || f.FieldType == typeof(int)) && f.Name != "num_coils")
                    coilNums[PadRuntime.Tok(f.Name)] = Convert.ToInt32(f.GetRawConstantValue());
        }
        int n;
        return coilNums.TryGetValue(PadRuntime.Tok(c), out n) ? n : -1;
    }

    public static string CoilPulse(string c, int ms) {
        int n = CoilNum(c);
        if (n < 0) return null;
        long own = 0;
        try { own = Mode.machine.settings.coil_settings[n].pulse_time_slider.current_value; } catch (Exception) { }
        if (ms > 0 && (own <= 0 || ms < own)) { Warden.pulse_for_ms((byte)n, (byte)ms); return "Warden.pulse_for_ms " + ms + " ms, its own " + own; }
        Warden.pulse((byte)n);
        return "Warden.pulse, its own " + own + " ms";
    }

    public static string CoilHold(string c, int power) {
        int n = CoilNum(c);
        if (n < 0) return null;
        Warden.set_pwm((byte)n, (byte)Math.Min(255, power * 255 / 32));
        return "Warden.set_pwm " + Math.Min(255, power * 255 / 32);
    }

    public static void CoilRelease(string c) {
        int n = CoilNum(c);
        if (n < 0) return;
        for (int i = 0; i < 3; i++) Warden.set_pwm((byte)n, 0);      // the game sends its off three times
    }

    // the trough's autolaunch_balls message, as the game's own multiballs send it (Cutler MB): Trough_mode
    // ejects n (RequestEject, counted in balls_in_play) and launches them; add_a_ball left the ball in the
    // shooter lane for the player
    public static string AddBalls(int n) {
        Mode.machine.append_message(PadRuntime.ModeId, Modes.trough_mode, Messages.autolaunch_balls, n);
        return "autolaunch_balls message to the trough, " + n + " ball(s)";
    }

    static Base_mode Base() { return Modes.modes.Values.OfType<Base_mode>().FirstOrDefault(); }

    // the base mode's ball save timer (the game adds 4 s of grace to every save it starts)
    public static string BallSave(int secs, int balls) {
        var b = Base();
        if (b == null || b.ballsave_timer == null) return "no base mode";
        if (b.ballsave_timer.isEnded() || b.ballsave_timer.seconds_remaining() < secs + 4)
            b.ballsave_timer.refresh(secs + 4.0);
        return "Base_mode.ballsave_timer " + b.ballsave_timer.seconds_remaining().ToString("0.0") + " s";
    }

    public static void BallSaveOff(int secs) {
        var b = Base();
        if (b != null && b.ballsave_timer != null && !b.ballsave_timer.isEnded() && b.ballsave_timer.seconds_remaining() <= secs + 4)
            b.ballsave_timer.refresh(0.0);
    }

    // PAD-2496: the seconds left of the game's own ball save (0: none runs), and that time set (0 ends it)
    public static double BallSaveLeft() {        // the game adds 4 s of hidden grace
        var b = Base();
        return b == null || b.ballsave_timer == null || b.ballsave_timer.isEnded() ? 0.0 : Math.Max(0.0, b.ballsave_timer.seconds_remaining() - 4.0);
    }
    public static void BallSaveSet(double secs) {
        var b = Base();
        if (b != null && b.ballsave_timer != null) b.ballsave_timer.refresh(secs > 0 ? secs + 4.0 : 0.0);
    }

    // ---- the champions' photos (PAD-2466): the game's own high scores, the players' last scores, whether its attract
    // or its initials entry is up, the letters put in so far and the names it gives when none are
    public static readonly string[] HouseNames = { "SCOOBY", "FRED", "DAPHNE", "SHAGGY", "VELMA", "SD", "NR", "FJ", "VD", "DB" };
    static readonly FieldInfo typedIn = typeof(Enter_initials_mode).GetField("initials", BindingFlags.Instance | BindingFlags.NonPublic | BindingFlags.Public);
    // a new score is in the table at once, under the player's character until its initials are finished
    public static bool HighScores(List<KeyValuePair<string, long>> into) {
        if (Mode.machine == null || Mode.machine.settings == null || Mode.machine.settings.high_scores == null) return false;
        foreach (var s in Mode.machine.settings.high_scores) into.Add(new KeyValuePair<string, long>(s.name, s.value));
        return true;
    }
    public static List<long> FinalScores() {
        return HasPlayers() ? Mode.machine.game.players.Select(p => p.score).ToList() : new List<long>();
    }
    static T Its<T>() where T : Mode { return Modes.modes == null ? null : Modes.modes.Values.OfType<T>().FirstOrDefault(); }
    public static bool AttractUp() { var m = Its<Attract_mode>(); return m != null && m.active; }
    public static bool EntryUp() { var m = Its<Enter_initials_mode>(); return m != null && m.active && !m.initials_are_finalized; }
    public static string Typed() {
        var a = typedIn == null ? null : typedIn.GetValue(Its<Enter_initials_mode>()) as char[];
        return a == null ? "" : new string(a);
    }

    public static long PlayerScore() { return HasPlayers() ? Mode.machine.game.player().score : 0; }
    public static void Award(long ask) { hook.score_points(ask, Tags); }
    public static string ScoreNote() { return "score_points(base bonus), score_multiplier " + Mode.machine.game.score_multiplier; }

    public static Dictionary<string, string> Voices() {
        if (callouts != null) return callouts;
        callouts = new Dictionary<string, string>();
        foreach (var f in typeof(global::Callouts).GetFields(BindingFlags.Static | BindingFlags.Public | BindingFlags.NonPublic))
            if (f.FieldType == typeof(string)) {
                var v = f.GetValue(null) as string;
                if (!string.IsNullOrEmpty(v)) callouts[f.Name] = v;
            }
        return callouts;
    }

    // -> the clip name the voice channel will take (watched by the core), how = what was done
    public static string Voice(string name, out string how) {
        string path;
        if (!Voices().TryGetValue(name, out path)) path = name;
        AudioClip clip = global::Callouts.get(path);
        if (clip == null) { how = null; return null; }
        Mode.machine.enqueue_callout(clip);
        how = "(" + clip.name + ", " + clip.length.ToString("0.00") + " s) queued as a callout";
        return clip.name;
    }

    // PAD-2367: a coil's number on the board, and the game's own dip under callouts (Machine.music_duck: 40 % kept, then
    // up again over half a second) at another depth
    public static int CoilNumber(string c) { return CoilNum(c); }
    static float dipLevel = 1f;
    public static void Duck(float keep) {
        var g = Mode.machine;
        if (keep < 0f || g == null || g.voice_channel == null) { dipLevel = 1f; return; }
        bool on = g.voice_channel.isPlaying || g.manual_duck;
        if (!on && dipLevel >= 1f) return;
        dipLevel = on ? keep : Mathf.MoveTowards(dipLevel, 1f, Time.unscaledDeltaTime * 2f);
        var s = g.settings;
        float full = (float)s.music_volume.current_value / s.music_volume.max *
            Mathf.Pow((float)s.master_volume.current_value / s.master_volume.max, 3f);
        g.music_channel.volume = g.precision_timing_channel.volume = full * dipLevel;
    }

    // PAD-2488, quiet hours: the game's master volume as it is now (0 to 11), how loud that is,
    // and the one method every message to the board goes through
    public static float QuietVolume() {
        var m = Mode.machine;
        return m == null || m.settings == null || m.settings.master_volume == null ? -1f : (float)m.settings.master_volume.current_value;
    }
    public static float QuietCurve(float v) { return v * v * v; }
    public static MethodInfo QuietSend() { return typeof(Warden).GetMethod("warden_send", new[] { typeof(byte[]) }); }
    public static void QuietPass(byte[] cmd) { Warden.warden_send(cmd); }
    public static int QuietFires(byte[] cmd) { return PadQuiet.WardenFires(cmd); }

    public static AudioSource VoiceChannel() { return Mode.machine.voice_channel; }

    // PAD-2138: the game's colour writes to its LED boards, remapped for the operator's Color Blind row.  The
    // r, g, b leaves of Warden (Unity's main thread); the byte[] forms only pass on to them, the palette ones
    // carry palette numbers, not colours, and are left as they are.
    static readonly Dictionary<string, Detour> ac = new Dictionary<string, Detour>();
    public static string AccessHook() {
        Type B = typeof(byte), O = typeof(bool);
        var got = new List<string>();
        Ac(got, "set_led", "AcSet", B, B, B, B, O);
        Ac(got, "set_led_full_color", "AcFull", B, B, B, B, O);
        Ac(got, "set_led_12_bit", "AcTwelve", B, B, B, B, O);
        Ac(got, "breathe_led", "AcBreathe", B, B, B, B, O);
        Ac(got, "chirp_led", "AcChirp", B, B, B, B, O);
        Ac(got, "blink_led", "AcBlink", B, B, B, B, B, O);
        Ac(got, "set_n_leds", "AcSetN", B, B, B, B, B, O);
        Ac(got, "blink_n_leds", "AcBlinkN", B, B, B, B, B, B, O);
        Ac(got, "set_all_leds", "AcAll", B, B, B, O);
        Ac(got, "crossfade_led", "AcFade", B, B, B, B, B, B, B, O);
        return PadAccess.Got(got);
    }
    static void Ac(List<string> got, string name, string ours, params Type[] args) {
        var d = PadAccess.Hook(typeof(Warden), name, args, ours, got);
        if (d != null) ac[name] = d;
    }
    static void AcSet(byte w, byte r, byte g, byte b, bool o) { PadAccess.Colour(w, ref r, ref g, ref b); PadAccess.Pass(ac["set_led"], () => Warden.set_led(w, r, g, b, o)); }
    static void AcFull(byte w, byte r, byte g, byte b, bool o) { PadAccess.Colour(w, ref r, ref g, ref b); PadAccess.Pass(ac["set_led_full_color"], () => Warden.set_led_full_color(w, r, g, b, o)); }
    static void AcTwelve(byte w, byte r, byte g, byte b, bool o) { PadAccess.Colour(w, ref r, ref g, ref b); PadAccess.Pass(ac["set_led_12_bit"], () => Warden.set_led_12_bit(w, r, g, b, o)); }
    static void AcBreathe(byte w, byte r, byte g, byte b, bool o) { PadAccess.Colour(w, ref r, ref g, ref b); PadAccess.Pass(ac["breathe_led"], () => Warden.breathe_led(w, r, g, b, o)); }
    static void AcChirp(byte w, byte r, byte g, byte b, bool o) { PadAccess.Colour(w, ref r, ref g, ref b); PadAccess.Pass(ac["chirp_led"], () => Warden.chirp_led(w, r, g, b, o)); }
    static void AcBlink(byte w, byte r, byte g, byte b, byte sp, bool o) { PadAccess.Colour(w, ref r, ref g, ref b); PadAccess.Pass(ac["blink_led"], () => Warden.blink_led(w, r, g, b, sp, o)); }
    static void AcSetN(byte w, byte n, byte r, byte g, byte b, bool o) { PadAccess.Colour(w, ref r, ref g, ref b); PadAccess.Pass(ac["set_n_leds"], () => Warden.set_n_leds(w, n, r, g, b, o)); }
    static void AcBlinkN(byte w, byte n, byte r, byte g, byte b, byte sp, bool o) { PadAccess.Colour(w, ref r, ref g, ref b); PadAccess.Pass(ac["blink_n_leds"], () => Warden.blink_n_leds(w, n, r, g, b, sp, o)); }
    static void AcAll(byte r, byte g, byte b, bool o) { PadAccess.Colour("all", ref r, ref g, ref b); PadAccess.Pass(ac["set_all_leds"], () => Warden.set_all_leds(r, g, b, o)); }
    static void AcFade(byte w, byte ra, byte ga, byte ba, byte rb, byte gb, byte bb, bool o) {
        PadAccess.Colour(w, ref ra, ref ga, ref ba); PadAccess.Colour(w, ref rb, ref gb, ref bb);
        PadAccess.Pass(ac["crossfade_led"], () => Warden.crossfade_led(w, ra, ga, ba, rb, gb, bb, o));
    }
    public static List<AudioSource> MusicSources() {
        return new List<AudioSource> { Mode.machine.music_channel, Mode.machine.precision_timing_channel };
    }

    public static List<string> Lamps() {
        return Lights.light_names == null ? new List<string>()
            : Lights.light_names.OrderBy(kv => kv.Key).Select(kv => kv.Value).Where(v => !string.IsNullOrEmpty(v)).ToList();
    }

    public static List<string> GameModes() {
        return Modes.modes.OrderBy(kv => kv.Key).Where(kv => kv.Value != null && kv.Key != PadRuntime.ModeId)
            .Select(kv => kv.Value.name ?? kv.Value.GetType().Name).ToList();
    }

    public static List<string> ModeClasses() {
        return Modes.modes.Values.Where(m => m != null && m.mode != PadRuntime.ModeId).Select(m => m.GetType().Name)
            .Distinct().OrderBy(x => x).ToList();
    }

    public static List<string> ScoreTags() {
        var g = Mode.machine.game;
        return g != null && g.recognized_tags != null ? g.recognized_tags : new List<string>();
    }

    public static List<string> ModeTags() {
        var g = Mode.machine.game;
        return g != null && g.mode_tags != null ? g.mode_tags : new List<string>();
    }
    // ---- PAD-2580: what chat's vote needs from the game (PadChat.cs) ----
    // the game's own scoring call: its multiplier is held at 1, it pays ten times what it is given (twice that while its
    // flippers are reversed)
    public static void ChatPoints(long points) {
        var g = Mode.machine.game;
        float x = g.score_multiplier;
        g.score_multiplier = 1f;
        try { g.score_points(false, points / (Warden.flippers_reversed ? 20 : 10), "base", "bonus"); }
        finally { g.score_multiplier = x; }
    }

    public static bool ChatExtraOk() { return HasPlayers() && Mode.machine.settings.tournament_mode.current_value == 0; }
    public static bool ChatExtra() {
        Mode.player().extra_ball++;
        Callouts.extra_ball_callout();
        return true;
    }

    // the game's own reversed flippers (it pays every score twice while they are)
    public static bool ChatCross(bool on, bool playing) {
        if (on) {
            if (Warden.flipper_state != Warden.Flipper_States.ENABLED || Warden.flippers_reversed) return false;
            Warden.reverse_flippers();
            return true;
        }
        if (Warden.flippers_reversed && Warden.flipper_state == Warden.Flipper_States.ENABLED) {
            if (playing) Warden.enable_flippers(); else Warden.disable_flippers();
        }
        return true;
    }

    public static void ChatLights() { ChatLamps.Arm(); }
    public static bool ChatLightsOk() { return ChatLamps.Armed; }
    public static MethodInfo ChatSend() { return QuietSend(); }
    public static void ChatPass(byte[] cmd) { Warden.warden_send(cmd); }
    public static byte[] ChatBlack(byte lamp, bool over) { return new byte[] { 62, (byte)(over ? 173 : 171), lamp, 0, 0, 0 }; }
    public static bool ChatDark(bool on) { return ChatLamps.Dark(on); }
}
}
