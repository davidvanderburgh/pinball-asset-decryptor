// glue_bj.cs - PadModes on Beetlejuice's framework (PAD-1418): Machine.modes_loaded, Modes.add_mode,
// a Mode(float priority) with an abstract Load(), Message structs (Messages.Event, DataInt),
// Switches.switches (labels and numbers: no symbols, so the symbol is the label in lower case with
// underscores), Mode.ScorePoints(points, switch, digits to round) (multipliers only for the switches
// it is given: none for null; 0 digits: no rounding), Media's static Audio fields (VOICE ones are
// the callouts) and Media.CalloutEnqueue.
using System;
using System.Collections.Generic;
using System.Linq;
using System.Reflection;
using UnityEngine;

namespace PadModes {

public class Hook : Mode {
    // a priority no mode of the game's has: stop() clears the lights of the priority's layer
    public Hook() : base(9001.25f) { mode = PadRuntime.ModeId; }

    public override void Load() { }

    public override int process_message(Message m) {
        try {
            var r = Loader.Runtime;
            // PAD-2369: an open menu's buttons: 1 stops the message here, before the game's own modes (ours is the first)
            if (m.Event == Messages.Event.switch_active && r.MenuHides(m.DataInt, true)) return 1;
            if (m.Event == Messages.Event.switch_inactive && r.MenuHides(m.DataInt, false)) return 1;
            switch (m.Event) {
                case Messages.Event.switch_active: r.OnSwitch(m.DataInt); break;
                case Messages.Event.new_game_started: r.OnNewGame(); break;
                case Messages.Event.ball_start: r.OnBallStart(); break;
                case Messages.Event.end_of_ball: r.OnBallEnd("the ball ended"); break;
                case Messages.Event.tilt: r.OnBallEnd("tilt"); break;
                case Messages.Event.ball_saved: r.GameEvent("ball_saved"); break;
                case Messages.Event.end_of_game: r.OnGameEnd(); break;
                case Messages.Event.mode_started: if (m.DataInt == Modes.attract_mode) r.OnGameEnd(); break;
            }
        } catch (Exception e) { Loader.Log("process_message: " + e); }
        return 0;
    }
}

public static class Glue {

    // PAD-2369: one of the game's light shows, once -> whether it still plays, and what stops it
    public static Func<bool> ShowPlay(string name, out Action stop) {
        BakedLightshow s;
        if (!Lightshows.bakedLightshows.TryGetValue(name, out s)) throw new Exception("the game has no light show of that name");
        s.Play(1);
        stop = s.Stop;
        return () => s.isPlaying;
    }

    // ---- PAD-1675: what a video mode needs from the game (PadVideo.cs) ----
    static bool flipWas;
    // off through the game's own call; back only if they were on (Warden.flippers_are_enabled)
    public static bool FlippersOff() { flipWas = Warden.flippers_are_enabled; Warden.disable_flippers(); return true; }
    public static void FlippersOn() { if (flipWas) Warden.enable_flippers(); }
    // the game turns them on again by itself (its watchdog answer while BaseMode runs): off again while we play
    public static List<string> CoilNames() {
        return typeof(Coils).GetFields(BindingFlags.Static | BindingFlags.Public).Where(f => f.FieldType == typeof(Coil)).Select(f => f.Name).ToList();
    }
    public static void FlippersKeepOff() { if (Warden.flippers_are_enabled) Warden.disable_flippers(); }
    // PAD-2373: a remote button, as the board's own answer sets one of these switches
    public static void SetSwitch(int n, bool on) { global::Switches.actually_set_hw_switch_state(n, on); }
    public static bool SwitchHeld(int n) { var s = global::Switches.get_switch_by_number(n); return s != null && s.isActive; }
    const int SearchKey = 1675001;          // our request in the game's own list of ball search holds
    public static void SearchPause(bool on) {
        try {
            var l = Game.DisableBallSearchRequests;
            if (l == null) return;
            l.Remove(SearchKey);
            if (on) l.Add(SearchKey);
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
    public const string Framework = "beetlejuice";
    static Hook hook;
    static List<Sw> sw;
    static Dictionary<string, Media.Audio> voices;

    // ---- PAD-2368: the game's own modes, changed (PadStock.cs)
    static Detour stockScore;
    static readonly Type[] hitArgs = { typeof(Switch) };
    public static void StockHooks() {
        if (PadStock.AnyScores) stockScore = PadStock.Hook(typeof(Mode), "ScorePoints",
            new[] { typeof(long), typeof(Switch), typeof(int) }, "StockScore");
        PadStock.OffByHandler("SwitchHit", hitArgs, "StockHit");
    }
    static long StockScore(Mode self, long points, Switch s, int digits) {
        long to = PadStock.Award(self.GetType().Name, points), r = 0;
        stockScore.Call(() => r = self.ScorePoints(to, s, digits));
        return r;
    }
    static void StockHit(Mode self, Switch s) {
        PadStock.Dispatch(self, "SwitchHit", hitArgs, s == null ? null : SwitchName((int)s.number), () => self.SwitchHit(s));
    }

    public static bool Ready() { return Machine.modes_loaded; }

    public static bool Ensure(PadRuntime r) {
        if (hook != null && Modes.modes.ContainsKey(PadRuntime.ModeId)) return false;
        if (hook == null) hook = new Hook();
        Modes.add_mode(hook);
        return true;
    }

    // ---- PAD-2042: in the place of the game's modes.  Every start of one of the game's modes is a
    // start_mode message (DataInt: the mode's id) put on the queue by Machine.append_message(Message),
    // or at its front by the private Machine.prepend_message(Message); every other overload ends in one of them.
    static Detour placeAppend, placePrepend;
    static MethodInfo prependMi;   // private in the game
    public static string Place(PadRuntime r) {
        var args = new[] { typeof(Message) };
        var flags = BindingFlags.Static | BindingFlags.Public;
        if (placeAppend == null)
            placeAppend = new Detour(typeof(Machine).GetMethod("append_message", flags, null, args, null),
                                     typeof(Glue).GetMethod("PlaceAppend", BindingFlags.Static | BindingFlags.NonPublic));
        if (placePrepend == null)
            placePrepend = new Detour(prependMi = typeof(Machine).GetMethod("prepend_message", BindingFlags.Static | BindingFlags.NonPublic | BindingFlags.Public, null, args, null),
                                      typeof(Glue).GetMethod("PlacePrepend", BindingFlags.Static | BindingFlags.NonPublic));
        // the Skillshot launches the ball and starts the base modes: it always runs (mkspkmodes refuses it)
        if (Modes.modes != null && Modes.modes.Values.Any(m => m is Skillshot_mode && r.PlaceClaims(new[] { m.title, m.name, m.GetType().Name })))
            Loader.Log("in the place of the game's modes: the game's Skillshot always runs (it launches the ball)");
        placeArmed = true;
        PlaceStarts(r);
        return placeAppend.Name + " and " + placePrepend.Name + " are looked at first";
    }
    static void PlaceAppend(Message msg) {
        Action go = () => placeAppend.Call(() => Machine.append_message(msg));
        if (!PlaceHeld(msg, go)) go();
    }
    static void PlacePrepend(Message msg) {
        Action go = () => placePrepend.Call(() => prependMi.Invoke(null, new object[] { msg }));
        if (!PlaceHeld(msg, go)) go();
    }
    static bool PlaceHeld(Message msg, Action go) {
        try {
            Mode m;
            var r = Loader.Runtime;
            return msg.Event == Messages.Event.start_mode && r != null && Modes.modes.TryGetValue(msg.DataInt, out m) && m != null
                && !m.active && m.mode != PadRuntime.ModeId && !(m is Skillshot_mode) && StartHook(m.GetType()) == null && r.PlaceHold(new[] { m.title, m.name, m.GetType().Name }, go);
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
            if (m == null || m.mode == PadRuntime.ModeId || m is Skillshot_mode || !r.PlaceClaims(new[] { m.title, m.name, m.GetType().Name })) continue;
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
        Action go = () => { if (!self.active) d.Call(() => ret = self.start()); };
        try {
            var r = Loader.Runtime;
            if (!self.active && r != null && r.PlaceHold(new[] { self.title, self.name, self.GetType().Name }, go)) return 0;
        } catch (Exception e) { Loader.Log("in the place of the game's modes: " + e.Message); }
        go();
        return ret;
    }

    public static int ModeCount() { return Modes.modes.Count; }
    public static void Poll(PadRuntime r) { LaunchPoll(); if (placeArmed) PlaceStarts(r); }

    public static string Sym(string label) {
        return string.Join("_", (label ?? "").ToLowerInvariant().Split(new[] { ' ', '-', '/', '.' },
            StringSplitOptions.RemoveEmptyEntries));
    }

    public static List<Sw> Switches() {
        if (sw != null || global::Switches.switches == null) return sw ?? new List<Sw>();
        sw = new List<Sw>();
        foreach (var s in global::Switches.switches)
            if (s != null && !string.IsNullOrEmpty(s.name) && !s.name.StartsWith("UNUSED"))
                sw.Add(new Sw(Sym(s.name), (int)s.number, s.name));
        return sw;
    }

    public static string SwitchName(int n) {
        foreach (var s in Switches()) if (s.Num == n) return s.Sym;
        return "#" + n;
    }

    public static bool HasPlayers() { return Machine.game != null && Machine.game.players != null && Machine.game.players.Count > 0; }
    // ---- balls and game modes (PAD-1424 start rules)
    // PAD-2137: the players in the game (co-op's team score and banner)
    public static int NumPlayers() { return HasPlayers() ? Machine.game.players.Count : 0; }
    static global::Player Up() { return HasPlayers() ? Machine.game.currentPlayer : null; }
    public static int BallsPerGame() { return Settings.balls_per_game; }
    // PAD-2132: practice mode - this ball is the player's last; the game's own count back at the game's end
    static int bpgWas = -1;
    public static string LastBall() {
        if (!HasPlayers()) return null;
        if (bpgWas < 0) bpgWas = Settings.balls_per_game;
        int ball = Math.Max(1, Ball());
        Settings.balls_per_game = ball;
        Up().balls_remaining = 1;      // the game ends on the balls the player has left, not on the ball's number (PAD-2367)
        return "balls per game " + bpgWas + " -> " + Settings.balls_per_game;
    }
    public static void LastBallUndo() { if (bpgWas >= 0) Settings.balls_per_game = bpgWas; bpgWas = -1; }
    public static int Ball() { var p = Up(); return p == null ? 0 : p.CurrentBall; }
    public static int Player() { return HasPlayers() ? Machine.game.current_player_index : 0; }
    public static void NoExtra() { var p = Up(); if (p != null) p.extra_balls = 0; }      // PAD-2367
    public static int ExtraBallsLeft() { var p = Up(); return p == null ? 0 : p.extra_balls; }
    public static int ExtraBallsAwarded() { var p = Up(); return p == null ? -1 : p.extra_balls; }
    public static int BallsInPlay() { return HasPlayers() ? Game.balls_in_play : -1; }

    // a running mode by its name in the port report (its title, else its class) and by its class
    public static List<string> RunningModes() {
        var o = new List<string>();
        foreach (var m in Modes.modes.Values)
            if (m != null && m.active && m.mode != PadRuntime.ModeId) {
                o.Add(m.GetType().Name);
                if (!string.IsNullOrEmpty(m.title)) o.Add(m.title);
            }
        return o;
    }

    // ---- lamps, coils, balls (PAD-1424)
    // Lamps on a light layer of ours (the hook's priority, above every game mode's); Off(layer)
    // hands a lamp back to the layers under it.
    const float Layer = 9001.25f;
    static int pendingLaunch;

    static SerialLED Led(string l) {
        string t = PadRuntime.Tok(l);
        return Lights.serialLEDs == null ? null : Lights.serialLEDs.FirstOrDefault(x => x != null && PadRuntime.Tok(x.name) == t);
    }

    public static bool LampSet(string l, Color32 c) {
        var led = Led(l);
        if (led == null) return false;
        PadAccess.Own(led.number, true);      // sent later, on the game's serial thread
        led.SetColor((Color)c, Layer, 1f);
        return true;
    }

    public static void LampRelease(string l) { var led = Led(l); if (led != null) { led.Off(Layer); PadAccess.Own(led.number, false); } }

    static Coil CoilOf(string c) {
        string t = PadRuntime.Tok(c);
        foreach (var f in typeof(Coils).GetFields(BindingFlags.Static | BindingFlags.Public))
            if (f.FieldType == typeof(Coil) && PadRuntime.Tok(f.Name) == t) return f.GetValue(null) as Coil;
        return null;
    }

    public static string CoilPulse(string c, int ms) {
        var k = CoilOf(c);
        if (k == null) return null;
        long own = k.pulse_time_ms;
        if (ms > 0 && ms < own) { k.pulse_for_ms((uint)ms); return "pulse_for_ms " + ms + " ms, its own " + own; }
        k.Pulse();
        return "Pulse, its own " + own + " ms";
    }

    public static string CoilHold(string c, int power) {
        var k = CoilOf(c);
        if (k == null) return null;
        k.SetPower((long)(power * 100 / 32));
        return "SetPower " + (power * 100 / 32) + "%";
    }

    public static void CoilRelease(string c) { var k = CoilOf(c); if (k != null) k.SetPower(0L); }

    // the trough ejects them (counted: lockedBalls goes down); the shooter lane launches every
    // ball that lands in it once asked while one is there (Poll asks until it takes)
    public static string AddBalls(int n) {
        Game.trough.RequestEject(n);
        pendingLaunch = 400;
        return "trough.RequestEject(" + n + "), then the shooter lane's autolaunch";
    }

    public static void LaunchPoll() {
        if (pendingLaunch <= 0) return;
        pendingLaunch--;
        if (Game.shooterLane != null && Game.shooterLane.RequestLaunch()) { pendingLaunch = 0; Loader.Log("shooter lane: autolaunch on"); }
    }

    public static string BallSave(int secs, int balls) {
        Machine.CallEvent(Messages.Event.award_timed_ballsave, secs);
        return "award_timed_ballsave " + secs + " s";
    }

    public static void BallSaveOff(int secs) { }       // the game's timed save runs out by itself

    // PAD-2496: the seconds left of the game's own ball save (0: none runs), and that time set (0 ends it)
    public static double BallSaveLeft() {
        var l = Modes.Get<Logic_mode>();
        return l == null || l.ballsave_timer == null || l.ballsave_timer.isEnded ? 0.0 : l.ballsave_timer.secondsRemaining;
    }
    public static void BallSaveSet(double secs) {
        if (BallSaveLeft() > 0) Modes.Get<Logic_mode>().ballsave_timer.refresh(secs);
        else if (secs > 0) BallSave((int)Math.Round(secs), 1);
    }

    // ---- the champions' photos (PAD-2466): the game's own high scores, the players' last scores, whether its attract
    // or its initials entry is up, the letters put in so far and the names it gives when none are
    public static readonly string[] HouseNames = { "LYDIA", "OTHO", "ADAM", "BARB", "JUNO" };
    static readonly FieldInfo typedIn = typeof(Enter_initials_mode).GetField("initials", BindingFlags.Instance | BindingFlags.NonPublic | BindingFlags.Public);
    // a new score is in the table at once, with an empty name until its initials are finished
    public static bool HighScores(List<KeyValuePair<string, long>> into) {
        if (Scores.high_scores == null) return false;
        foreach (var s in Scores.high_scores) into.Add(new KeyValuePair<string, long>(s.name, s.score));
        return true;
    }
    public static List<long> FinalScores() {
        return HasPlayers() ? Machine.game.players.Select(p => p.score).ToList() : new List<long>();
    }
    static T Its<T>() where T : Mode { return Modes.modes == null ? null : Modes.modes.Values.OfType<T>().FirstOrDefault(); }
    public static bool AttractUp() { var m = Its<Attract_mode>(); return m != null && m.active; }
    public static bool EntryUp() { var m = Its<Enter_initials_mode>(); return m != null && m.active && !m.initials_are_finalized; }
    public static string Typed() {
        var a = typedIn == null ? null : typedIn.GetValue(Its<Enter_initials_mode>()) as List<char>;
        return a == null ? "" : new string(a.ToArray());
    }

    public static long PlayerScore() { return HasPlayers() ? Machine.game.currentPlayer.score : 0; }
    public static void Award(long ask) { hook.ScorePoints(ask, null, 0); }
    public static string ScoreNote() { return "Mode.ScorePoints(points, no switch, 0 digits)"; }

    static Dictionary<string, Media.Audio> VoiceTable() {
        if (voices != null) return voices;
        voices = new Dictionary<string, Media.Audio>();
        foreach (var f in typeof(Media).GetFields(BindingFlags.Static | BindingFlags.Public | BindingFlags.NonPublic))
            if (f.FieldType == typeof(Media.Audio)) {
                var a = f.GetValue(null) as Media.Audio;
                if (a != null && a.type == Media.AUDIO_TYPE.VOICE && !string.IsNullOrEmpty(a.path)) voices[f.Name] = a;
            }
        return voices;
    }

    public static Dictionary<string, string> Voices() { return VoiceTable().ToDictionary(kv => kv.Key, kv => kv.Value.path); }

    public static string Voice(string name, out string how) {
        Media.Audio a;
        AudioClip clip = VoiceTable().TryGetValue(name, out a) ? a.clip : null;
        if (clip == null) { how = null; return null; }
        float t = Media.CalloutEnqueue(clip);
        how = "(" + clip.name + ", " + clip.length.ToString("0.00") + " s) queued as a callout (CalloutEnqueue " + t.ToString("0.00") + ")";
        return clip.name;
    }

    // PAD-2367: a coil's number on the board, and the game's own dip under callouts at another depth (its ducking factor
    // runs to its own depth by itself; -1 leaves it to that)
    public static int CoilNumber(string c) { var k = CoilOf(c); return k == null ? -1 : (int)k.number; }
    public static void Duck(float keep) { if (keep >= 0f && Media.Duck) Media.system_ducking_factor = keep; }

    // PAD-2488, quiet hours: the game's master volume as it is now (0 to 11), how loud that is,
    // and the one method every message to the board goes through
    public static float QuietVolume() { return Settings.master_volume_setting == null ? -1f : (float)Settings.master_volume; }
    public static float QuietCurve(float v) { return v * v * v; }
    public static MethodInfo QuietSend() { return typeof(Warden).GetMethod("warden_send", new[] { typeof(byte[]) }); }
    public static void QuietPass(byte[] cmd) { Warden.warden_send(cmd); }
    public static int QuietFires(byte[] cmd) { return PadQuiet.WardenFires(cmd); }

    public static AudioSource VoiceChannel() { return Media.voice_channel; }

    // PAD-2138: the game's colour writes to its LED boards, remapped for the operator's Color Blind row.  The
    // game's serial worker thread sends each changed LED with SerialWriteQueue.updateLight; it is done here in
    // its place, as the game does it, with the colour remapped on the way.  The LED's own colours are left
    // alone, so the game's change checks still work.  The service menu's own direct writes to Warden are not
    // remapped.
    const BindingFlags acPriv = BindingFlags.Instance | BindingFlags.NonPublic;
    static readonly FieldInfo acSerial = typeof(SerialWriteQueue).GetField("serial", acPriv),
                              acRunning = typeof(SerialWriteQueue).GetField("running", acPriv);
    static SerialWriteQueue acQueue;
    static System.IO.Ports.SerialPort acPort;
    public static string AccessHook() {
        if (acSerial == null || acRunning == null) throw new Exception("SerialWriteQueue is not as it was");
        var got = new List<string>();
        PadAccess.Hook(typeof(SerialWriteQueue), "updateLight", new[] { typeof(SerialLED) }, "AcUpdate", got);
        return PadAccess.Got(got);
    }
    static void AcUpdate(SerialWriteQueue self, SerialLED light) {
        try {
            if (self != acQueue) { acPort = (System.IO.Ports.SerialPort)acSerial.GetValue(self); acQueue = self; }
            while (acPort.BytesToWrite > 0 && (bool)acRunning.GetValue(self)) System.Threading.Thread.Sleep(0);
            Color c = light.rendered_color;
            byte r0 = (byte)Mathf.Clamp(Mathf.RoundToInt(c.r * 255f), 0, 255), g0 = (byte)Mathf.Clamp(Mathf.RoundToInt(c.g * 255f), 0, 255),
                 b0 = (byte)Mathf.Clamp(Mathf.RoundToInt(c.b * 255f), 0, 255), r = r0, g = g0, b = b0;
            PadAccess.Colour(light.number, PadAccess.Held(light.number), ref r, ref g, ref b);
            if (r != r0 || g != g0 || b != b0) c = new Color(r / 255f, g / 255f, b / 255f, c.a);
            byte n = (byte)light.number;
            switch (light.rendered_firmware_effect.type) {
                case SerialLED.FirmwareEffectTypes.NONE: Warden.set_led_full_color(n, c, false); break;
                case SerialLED.FirmwareEffectTypes.BLINK: Warden.blink_led_full_color(n, c, (byte)light.rendered_firmware_effect.speed, false); break;
                case SerialLED.FirmwareEffectTypes.BREATHE: Warden.breathe_led_full_color(n, c, false); break;
                case SerialLED.FirmwareEffectTypes.RAINBOW: Warden.rainbow_led(n, false); break;
                default: Debug.LogError("LED '" + light.name + "': Unrecognized firmware effect"); return;
            }
            light.needsWardenUpdate = false;
        } catch (Exception) { }
    }
    public static List<AudioSource> MusicSources() {
        return new List<AudioSource> { Media.primary_music_channel, Media.secondary_music_channel };
    }

    public static List<string> Lamps() {
        return Lights.serialLEDs == null ? new List<string>()
            : Lights.serialLEDs.Where(l => l != null && !string.IsNullOrEmpty(l.name)).Select(l => l.name).Distinct().ToList();
    }

    public static List<string> GameModes() {
        return Modes.modes.OrderBy(kv => kv.Key).Where(kv => kv.Value != null && kv.Key != PadRuntime.ModeId)
            .Select(kv => string.IsNullOrEmpty(kv.Value.title) ? kv.Value.GetType().Name : kv.Value.title).ToList();
    }

    public static List<string> ModeClasses() {
        return Modes.modes.Values.Where(m => m != null && m.mode != PadRuntime.ModeId).Select(m => m.GetType().Name)
            .Distinct().OrderBy(x => x).ToList();
    }

    public static List<string> ScoreTags() { return new List<string>(); }
    public static List<string> ModeTags() { return new List<string>(); }
    // ---- PAD-2580: what chat's vote needs from the game (PadChat.cs) ----
    public static void ChatPoints(long points) { hook.ScorePoints(points, null, 0); }

    public static bool ChatExtraOk() { var p = Up(); return p != null && p.total_extra_balls_awarded < Settings.max_extra_balls; }
    public static bool ChatExtra() {
        var p = Up();
        int was = p.extra_balls;
        p.AwardExtraBall();
        return p.extra_balls > was;
    }

    // each flipper on the other side's button; the one with a button of its own keeps it
    public static bool ChatCross(bool on, bool playing) {
        if (!on) { if (playing) Warden.enable_flippers(); return true; }
        if (!Warden.flippers_are_enabled || Flippers.flippers.Count < 2) return false;
        Warden.disable_flippers();
        foreach (var f in Flippers.flippers)
            f.Configure(f.button == global::Switches.LeftFlipperButton ? global::Switches.RightFlipperButton
                        : f.button == global::Switches.RightFlipperButton ? global::Switches.LeftFlipperButton : null);
        Warden.flippers_are_enabled = true;
        return true;
    }

    // a black layer of ours over every one of the game's own
    const float ChatLayer = 9003f;
    public static void ChatLights() { }
    public static bool ChatLightsOk() { return Lights.serialLEDs != null && Lights.serialLEDs.Count > 0; }
    public static MethodInfo ChatSend() { return QuietSend(); }
    public static void ChatPass(byte[] cmd) { Warden.warden_send(cmd); }
    public static byte[] ChatBlack(byte lamp, bool over) { return null; }       // the layer does it
    public static bool ChatDark(bool on) {
        if (!ChatLightsOk()) return false;
        foreach (var l in Lights.serialLEDs) if (l != null) { if (on) l.SetColor(Color.black, ChatLayer, 1f); else l.Off(ChatLayer); }
        return true;
    }
}
}
