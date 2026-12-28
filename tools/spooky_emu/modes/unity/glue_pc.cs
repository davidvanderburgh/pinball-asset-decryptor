// glue_pc.cs - PadModes on the pinballController framework (PAD-1418): Texas Chainsaw Massacre
// (built with -d:TCM, Unity 2019), Halloween and Ultraman (Pinotaur).
//
// The game finds a mode's handlers by name, by reflection: sw_<symbol>_active(), sw_any(),
// evt_<event>().  A handler returning false stops the switch or event for the modes after it,
// so ours always return true.
//
//   Halloween, Ultraman  AddMode(m, 0) puts ours first in _modes; processMessage calls every mode's
//                        sw_any(number, symbol, state) before its sw_<symbol>_active, so ours sees
//                        every hit first.  Score(amount, force: true) adds the amount as it is (no
//                        multiplier, no rounding).  Mode.bail_on_tilt is true by default: ours is not.
//   Texas Chainsaw       add_mode(m) appends; switches go through a private cache
//                        (_cachedMethods["sw_<symbol>_active"], walked last to first) and sw_any only
//                        runs if no mode stopped the switch, so ours puts one generated handler per
//                        switch at the end of each cache list: it runs first.  The service menu drops
//                        added modes (destroyOnMenuEntry): Ensure() adds ours again.  addScore(amount,
//                        0, notValidForComboBet: true): amount x the playfield multiplier (1 or 2).
//
// The game's start and its balls are polled (PadRuntime.Track): Texas Chainsaw calls
// evt_game_started with no argument and Halloween with one, so no one signature takes both.
using System;
using System.Collections;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Reflection.Emit;
using UnityEngine;

namespace PadModes {

public class Hook : Mode {
    public Hook(pinballController g) : base(g, 9001, "PAD custom modes", "system") {
        // Halloween's Mode stops a tilted game's switches and events for bail_on_tilt modes, and
        // makes every mode one; Ultraman's has no such property (and no tilt gating)
        var bail = typeof(Mode).GetProperty("bail_on_tilt");
        if (bail != null && bail.CanWrite) bail.SetValue(this, false, null);
    }

#if !TCM
    public override bool sw_any(int sw, string name, int state) {
        if (PadVideo.Owns(sw)) return false;     // PAD-1675: a play's buttons are its own (Start would add a player)
        if (PadPage.Owns(sw)) return false;      // PAD-2130: the settings page's flipper buttons, while it is open
        try { if (Loader.Runtime.MenuHides(sw, state == 1)) return false; }      // PAD-2369: an open menu's buttons
        catch (Exception e) { Loader.Log("menu: " + e); }
        try {
            if (state == 1 && name == "startButton") Glue.StartPressed();
            if (state == 1) Loader.Runtime.OnSwitch(sw);
        } catch (Exception e) { Loader.Log("sw_any: " + e); }
        return true;
    }

    // ours is first in _modes, so this runs before skillshotMode's evt_ball_started reads GameMode
    public bool evt_ball_started(string msg) {
        try { Glue.ChallengeBall(); } catch (Exception e) { Loader.Log("evt_ball_started: " + e); }
        return true;
    }
#endif

    // Texas Chainsaw's generated handlers call this (one per switch, the number baked in)
    public static bool Hit(int sw) {
        if (PadVideo.Owns(sw) || PadPage.Owns(sw)) return false;     // PAD-1675, PAD-2130: a play's or the settings page's buttons
        try { if (Loader.Runtime.MenuHides(sw, true)) return false; }      // PAD-2369: an open menu's buttons
        catch (Exception e) { Loader.Log("menu: " + e); }
        try { Loader.Runtime.OnSwitch(sw); } catch (Exception e) { Loader.Log("switch: " + e); }
        return true;
    }

    public bool evt_ball_ending(string msg) {
        try { Loader.Runtime.OnBallEnd("the ball ended"); } catch (Exception e) { Loader.Log("evt_ball_ending: " + e); }
        return true;
    }

    // the game's ball save served a ball back (PAD-1424 start_on ball_saved)
#if TCM
    public bool evt_ballSaved_regular(string msg) {
#else
    public bool evt_ball_saving(string msg) {
#endif
        try { Loader.Runtime.GameEvent("ball_saved"); } catch (Exception e) { Loader.Log("ball saved: " + e); }
        return true;
    }
}

public static class Glue {

    // PAD-2369: one of the game's light shows by its file's name, once -> whether it still plays, and what stops it.  A
    // show of our own made from the file: the game's one may be playing.  The game's manager plays one at a time.
    static readonly Dictionary<string, global::LightShow> ourShows = new Dictionary<string, global::LightShow>();
    public static Func<bool> ShowPlay(string name, out Action stop) {
        global::LightShow s;
        if (!ourShows.TryGetValue(name, out s)) ourShows[name] = s = new global::LightShow(name);
        s.reset();
        s.play();
        stop = () => lightShowManager.stop_show(s);
        return () => lightShowManager.shows.Contains(s);
    }

    // ---- PAD-1675: what a video mode needs from the game (PadVideo.cs) ----
#if TCM
    public static bool FlippersOff() { G.flippermode.disable_flippers(); return true; }
    public static void FlippersOn() { G.flippermode.enable_flippers(); }
    // PAD-2373: a remote button, as the game's loop takes a switch from the board
    public static void SetSwitch(int n, bool on) { var m = Warden.switchMakeString(n, on); G.processMessage(m.Item1, m.Item2); }
    public static bool SwitchHeld(int n) { return n >= 0 && n < 256 && G.getSwitchState((byte)n) == 1; }
    static bool searchWas = true, searchMine;
    public static void SearchPause(bool on) {
        try {
            var b = G.ballsearch;
            if (b == null) return;
            if (on) { if (!searchMine) { searchWas = b.searchEnabled; searchMine = true; } b.searchEnabled = false; }
            else if (searchMine) { b.searchEnabled = searchWas; searchMine = false; }
        } catch (Exception) { }
    }
#else
    // Halloween, Ultraman: one call for all four flippers; the game keeps no state of them (on while a ball plays)
    public static bool FlippersOff() { G.disable_flippers(); return true; }
    public static void FlippersOn() { G.enable_flippers(); }
    // PAD-2373: a remote button, as the game's loop takes a switch from the board
    public static void SetSwitch(int n, bool on) {
        Pinotar.keystates[n] = Pinotar.rawkeystates[n] = (byte)(on ? 1 : 0);
        G.processMessage(new Dictionary<string, int> { { on ? "_active" : "_inactive", n } });
    }
    public static bool SwitchHeld(int n) {
        var k = Pinotar.keystates;
        return k != null && n >= 0 && n < k.Count && SwitchConfig.getState((byte)n, (byte)k[n]) == 1;
    }
    static bool searchMine;
    public static void SearchPause(bool on) {
        try {
            if (G.ballsearch == null) return;
            if (on) { G.ballsearch.disableSearch(); searchMine = true; }
            else if (searchMine) { G.ballsearch.reset_search(); searchMine = false; }
        } catch (Exception) { }
    }
#endif
    public static void FlippersKeepOff() { }
#if TCM
    public static List<string> CoilNames() { return coilControl.coils != null ? coilControl.coils.Keys.ToList() : new List<string>(); }
#else
    public static List<string> CoilNames() { return G.Coils != null ? G.Coils.Keys.ToList() : new List<string>(); }
#endif
    // PAD-2164: inactivity: the game's timer-like delays (IdlePause.TimerLike: a mode's timeout, a hurry-up, the ball
    // save) wait with their time left kept; ejects, checks and searches run on
    static readonly Dictionary<Delayed, double> idleHeld = new Dictionary<Delayed, double>();
#if TCM
    static string DelayName(Delayed d) { return d.Name; }
    static double DelayLeft(Delayed d) { return d.timeInTicks; }
    static void DelayFreeze(Delayed d) { d.timeInTicks = int.MaxValue / 2; }
    static void DelaySet(Delayed d, double left) { d.timeInTicks = (int)left; }
#else
    static double GameNow() { return (DateTime.UtcNow - new DateTime(1970, 1, 1, 0, 0, 0)).TotalSeconds; }   // Spooky.Time.GetTime's
    static string DelayName(Delayed d) { return d.DelayName; }
    static double DelayLeft(Delayed d) { return d.Time - GameNow(); }
    static void DelayFreeze(Delayed d) { d.Time = GameNow() + 1e7; }
    static void DelaySet(Delayed d, double left) { d.Time = GameNow() + left; }
#endif
    public static string TimersHold(bool on) {
        var l = delaySystem.delays;
        if (on) {
            idleHeld.Clear();
            if (l != null) foreach (var d in l.ToArray()) if (d != null && IdlePause.TimerLike(DelayName(d))) { idleHeld[d] = DelayLeft(d); DelayFreeze(d); }
            return idleHeld.Count + " of the game's timed delays" + (idleHeld.Count > 0 ? ": " + string.Join(", ", idleHeld.Keys.Select(DelayName).Distinct().ToArray()) : "");
        }
        int n = 0;
        foreach (var kv in idleHeld) if (l != null && l.Contains(kv.Key)) { DelaySet(kv.Key, kv.Value); n++; }
        idleHeld.Clear();
        return n + " of the game's timed delays";
    }
#if TCM
    public const string Framework = "pinballController-tcm";
#else
    public const string Framework = "pinballController";
#endif
    static Hook hook;
    static List<Sw> sw;
    static Dictionary<string, string> paths;

    internal static pinballController G {
#if TCM
        get { return pinAPI.game; }
#else
        get { return Pinotar._game; }
#endif
    }

    // ---- PAD-2368: the game's own modes, changed (PadStock.cs)
    static Detour stockScore;
    public static void StockHooks() {
#if TCM
        if (PadStock.AnyScores) stockScore = PadStock.Hook(typeof(pinballController), "addScore",
            new[] { typeof(int), typeof(double), typeof(bool) }, "StockScore");
#else
        if (PadStock.AnyScores) stockScore = PadStock.Hook(typeof(pinballController), "Score",
            new[] { typeof(long), typeof(bool), typeof(bool) }, "StockScore");
#endif
        PadStock.OffByMethod();
    }
#if TCM
    static long StockScore(pinballController self, int amount, double theDelay, bool noCombo) {
        int to = PadStock.AwardInt(PadStock.Caller(), amount); long r = 0;
        stockScore.Call(() => r = self.addScore(to, theDelay, noCombo));
        return r;
    }
#else
    static long StockScore(pinballController self, long amount, bool force, bool dontApply) {
        long to = PadStock.Award(PadStock.Caller(), amount), r = 0;
        stockScore.Call(() => r = self.Score(to, force, dontApply));
        return r;
    }
#endif

    public static bool Ready() {
        var g = G;
        if (g == null || g._modes == null || g._modes.Count == 0 || g.soundmanager == null) return false;
#if TCM
        return g.soundmanager.finishedLoading == -2;
#else
        return g.soundmanager.finishedLoading <= -2;
#endif
    }

    public static bool Ensure(PadRuntime r) {
        var g = G;
        if (hook == null) hook = new Hook(g);
        bool added = false;
        if (!g._modes.Contains(hook)) {
#if TCM
            g.add_mode(hook);
#else
            g.AddMode(hook, 0);
#endif
            added = true;
        }
#if TCM
        if (HookSwitches(g)) Loader.Log("switch handlers: one per switch at the end of the game's switch cache (" + Switches().Count + ")");
#endif
        return added;
    }

#if TCM
    // One generated sw_<symbol>_active per switch, the last in its cache list (so the first called),
    // returning true.  Again whenever the game rebuilt its cache or the menu dropped ours.
    static bool HookSwitches(pinballController g) {
        var f = typeof(pinballController).GetField("_cachedMethods", BindingFlags.Instance | BindingFlags.NonPublic);
        var cache = f == null ? null : f.GetValue(g) as Dictionary<string, List<ValueTuple<MethodInfo, Mode>>>;
        if (cache == null) return false;
        var hit = typeof(Hook).GetMethod("Hit", BindingFlags.Static | BindingFlags.Public);
        bool any = false;
        foreach (var s in Switches()) {
            string key = "sw_" + s.Sym + "_active";
            List<ValueTuple<MethodInfo, Mode>> l;
            if (!cache.TryGetValue(key, out l)) cache[key] = l = new List<ValueTuple<MethodInfo, Mode>>();
            if (l.Count > 0 && l[l.Count - 1].Item2 == hook) continue;
            for (int i = l.Count - 1; i >= 0; i--) if (l[i].Item2 == hook) l.RemoveAt(i);
            var dm = new DynamicMethod("pad_" + key, typeof(bool), Type.EmptyTypes, typeof(Hook).Module, true);
            var il = dm.GetILGenerator();
            il.Emit(OpCodes.Ldc_I4, s.Num);
            il.Emit(OpCodes.Call, hit);
            il.Emit(OpCodes.Ret);
            l.Add(new ValueTuple<MethodInfo, Mode>(dm, hook));
            any = true;
        }
        return any;
    }
#endif

#if TCM
    // ---- PAD-2042: in the place of the game's modes.  Texas Chainsaw's game modes (the doors, the chases,
    // the hook lock ...) are made when they start and join through pinballController.add_mode.
    static Detour placeDetour;
    public static string Place(PadRuntime r) {
        if (placeDetour == null)
            placeDetour = new Detour(typeof(pinballController).GetMethod("add_mode", new[] { typeof(Mode), typeof(bool) }),
                                     typeof(Glue).GetMethod("PlaceAdd", BindingFlags.Static | BindingFlags.NonPublic));
        return placeDetour.Name + " is looked at first";
    }
    static void PlaceAdd(pinballController self, Mode m, bool menuMode) {
        try {
            var b = Loader.Runtime;
            if (b != null && m != null && m != hook && !menuMode && self._modes != null && !self._modes.Contains(m)
                && b.PlaceHold(new[] { m.Name, m.GetType().Name }, () => placeDetour.Call(() => self.add_mode(m, menuMode))))
                return;
        } catch (Exception e) { Loader.Log("in the place of the game's modes: " + e.Message); }
        placeDetour.Call(() => self.add_mode(m, menuMode));
    }
#else
    // Halloween and Ultraman start their modes in each mode's own code (a flag of its own): no one call to hold
    public static string Place(PadRuntime r) { throw new Exception("this game starts its modes in their own code"); }
#endif

    public static int ModeCount() { return G._modes.Count; }

    public static void Poll(PadRuntime r) {
        var g = G;
#if !TCM
        try { HoldPoll(r, g); } catch (Exception e) { Loader.Log("start hold: " + e); }
#endif
#if TCM
        r.Track(g.gameStarted, g.current_player_number, g.ball, g.tiltmode != null && g.tiltmode.tilted);
#else
        r.Track(g.gameStarted && !(g.machinemode != null && g.machinemode.gameended), g.getCurrentPlayer(), g.ball,
            g.tiltmode != null && g.tiltmode.tilted);
#endif
    }

#if !TCM
    // ------------------------------------------------------------ START BUTTON HOLD (PAD-1623)
    // Halloween and Ultraman have no mode-select menu: holding Start 3 s in attract (free play)
    // plays a one-ball wizard game, the one the START BUTTON HOLD feature setting names
    // (machineMode.StartButtonWasHeld: GameMode = GetGameModeFromString(start_hold_game_mode.value),
    // any name it does not know is Normal).  Each start_hold mode of ours is one more choice of that
    // setting; holding Start with it chosen starts a game, and ours makes it the wizard kind
    // (GameMode TheNightUltraBrothers: one ball, the stock rules, skill shot and ball save off),
    // takes the stock wizard out the frame skillshotMode adds it (before its 0.6 s set-up) and has
    // the runtime play just that mode.  The game builds its settings afresh at boot and whenever the
    // service menu closes (LoadSettingsFromFiles: a new Game_Features, values matched by name, an
    // unknown one OFF, saved straight back), so a choice of ours would come back OFF: the runtime
    // keeps it (pad_start_hold_choice.txt) and puts it back on each new setting object.
    static readonly Dictionary<string, CMode> holdOpts = new Dictionary<string, CMode>();
    static bool holdIdle, holdSeen, holdDecided;
    static string holdLast;
    static setting_options holdOf;     // the setting object ours were added to

    static setting_options HoldSetting() {
        var f = G.game_features;
        return f == null ? null : f.start_hold_game_mode;
    }

    static string HoldValue(setting_options s) {
        if (s == null || s.options == null || s.which < 0 || s.which >= s.options.Count) return null;
        return Convert.ToString(s.options[(int)s.which]);
    }

    // beside the game's own settings (staticVars.safe_location: /game/ on a machine), so an update
    // or the rig's fresh pad/ folder each boot does not lose it
    public static string HoldChoiceFile(PadRuntime r) {
        string d = staticVars.safe_location;
        if (string.IsNullOrEmpty(d) || !Directory.Exists(d)) d = r.Dir ?? ".";
        return Path.Combine(d, "pad_start_hold_choice.txt");
    }

    static void HoldPoll(PadRuntime r, pinballController g) {
        var s = HoldSetting();
        if (s == null || s.options == null) return;
        foreach (var m in r.All) {
            if (!m.Challenge) continue;
            string name = holdOpts.Where(kv => kv.Value == m).Select(kv => kv.Key).FirstOrDefault();
            if (name == null) {
                name = (m.Title ?? "").Trim().ToUpperInvariant();
                if (name.Length == 0) name = m.Name.ToUpperInvariant();
                if (name.Length > 20) name = name.Substring(0, 20).Trim();
                string b = name;
                for (int i = 2; s.options.Contains(name) || holdOpts.ContainsKey(name); i++) name = b + " " + i;
                holdOpts[name] = m;
                Loader.Log(m.Name + ": START BUTTON HOLD choice \"" + name + "\" (Feature Settings)");
            }
            if (!s.options.Contains(name)) s.options.Add(name);
        }
        if (holdOpts.Count == 0) return;
        string now = HoldValue(s);
        if (!ReferenceEquals(s, holdOf)) {             // the game's settings, (re)loaded
            holdOf = s;
            string want = null;
            try { if (File.Exists(HoldChoiceFile(r))) want = File.ReadAllText(HoldChoiceFile(r)).Trim(); } catch (Exception) { }
            Loader.Log("START BUTTON HOLD (re)loaded: " + now + "; ours kept " + (want ?? "nothing") +
                       " (" + HoldChoiceFile(r) + ")");
            if (want != null && holdOpts.ContainsKey(want) && now != want && s.which == 0) {
                s.which = s.options.IndexOf(want);
                Loader.Log("START BUTTON HOLD back to " + want + " (the game reloads a choice it does not know as OFF)");
                now = want;
            }
            holdLast = now;
        } else if (now != holdLast) {
            holdLast = now;
            try { File.WriteAllText(HoldChoiceFile(r), now ?? ""); } catch (Exception e) { Loader.Log("pad_start_hold_choice.txt: " + e.Message); }
            Loader.Log("START BUTTON HOLD is now " + now);
        }
        var mm = g.machinemode;
        if (mm != null && mm.startButtonWasHeld) holdSeen = true;
        if (!g.gameStarted) holdDecided = false;
        if (r.Challenge != null && g.gameStarted) {
            if (g.theNightUltraBros != null) { DropStock(g, g.theNightUltraBros); g.theNightUltraBros = null; }
            if (g.wizardmode != null) { DropStock(g, g.wizardmode); g.wizardmode = null; }
        }
    }

    static void DropStock(pinballController g, Mode m) {
        delaySystem.cancel_delayed("", m.Name, true);
        g.remove_mode(m);
        Loader.Log("challenge game: the stock wizard " + m.GetType().Name + " taken out");
    }

    public static void StartPressed() {
        var g = G;
        holdIdle = g.freeplay && !g.gameStarted;
        holdSeen = false;
    }

    // the game's first ball: a challenge game of ours, or a normal one
    public static void ChallengeBall() {
        var g = G; var r = Loader.Runtime;
        if (holdDecided || !g.gameStarted) return;
        holdDecided = true;
        r.Challenge = null;
        bool held = holdIdle && (holdSeen || (g.machinemode != null && g.machinemode.startButtonWasHeld));
        holdIdle = holdSeen = false;
        if (!held) return;
        string v = HoldValue(HoldSetting());
        CMode m;
        if (v == null || !holdOpts.TryGetValue(v, out m)) return;
        g.GameMode = modeConfig.GameModes.TheNightUltraBrothers;
        r.Challenge = m;
        Loader.Log("Start held with START BUTTON HOLD " + v + ": a challenge game of " + m.Name + " (one ball, only it plays)");
    }
#endif

    public static List<Sw> Switches() {
        if (sw != null && sw.Count > 0) return sw;
        sw = new List<Sw>();
        if (SwitchConfig.switchKeyNum == null) return sw;
        foreach (var kv in SwitchConfig.switchKeyNum.OrderBy(kv => kv.Value)) {
            if (Placeholder(kv.Key)) continue;
            string label = SwitchConfig.switch_labels != null && SwitchConfig.switch_labels.ContainsKey(kv.Key)
                ? Convert.ToString(SwitchConfig.switch_labels[kv.Key]) : kv.Key;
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

    public static bool HasPlayers() { var g = G; return g != null && g.players != null && g.players.Count > 0; }

    // ---- the champions' photos (PAD-2466): the game's own high scores, the players' last scores, whether its attract
    // or its initials entry is up, the letters put in so far and the names it gives when none are
    public static List<long> FinalScores() { return HasPlayers() ? G.players.Select(p => (long)p.score).ToList() : new List<long>(); }
    public static bool AttractUp() { var g = G; return g != null && g.attractmode != null && g.attractmode.modestarted; }
    public static bool EntryUp() { var g = G; return g != null && g.highscoremode != null && g.highscoremode.modeStarted; }
#if TCM
    public static readonly string[] HouseNames = { "FRANK", "SALLY", "PAM", "JERRY", "KIRK" };
    static readonly FieldInfo typedIn = typeof(highscoreMode).GetField("initials", BindingFlags.Instance | BindingFlags.NonPublic | BindingFlags.Public);
    public static bool HighScores(List<KeyValuePair<string, long>> into) {
        if (highscoreHandler.top_scores == null) return false;
        foreach (var s in highscoreHandler.top_scores) into.Add(new KeyValuePair<string, long>(s.theName, s.theScore));
        return true;
    }
    public static string Typed() {
        var a = typedIn == null ? null : typedIn.GetValue(G.highscoremode) as string[];
        return a == null ? "" : string.Concat(a);
    }
#else
    public static readonly string[] HouseNames = { "EKS", "RUS" };
    // a new score is in the table at once, with no name until its initials are finished
    public static bool HighScores(List<KeyValuePair<string, long>> into) {
        if (highscoreHandler.classic_scores == null) return false;
        foreach (var s in highscoreHandler.classic_scores) into.Add(new KeyValuePair<string, long>(s.name, s._score));
        return true;
    }
    public static string Typed() { var m = G.highscoremode; return m.init_0 + m.init_1 + m.init_2; }
#endif

    // PAD-2137: the players in the game (co-op's team score and banner)
    public static int NumPlayers() { return HasPlayers() ? G.players.Count : 0; }

    // ---- lamps, coils, balls (PAD-1424)
    // Lamps by the game's LightConfig name.  Texas Chainsaw's Warden RGB system has an overlay layer
    // (led_disable(..., isOverlay) hands the lamp back); Halloween and Ultraman's Pinotar has one
    // layer, last write wins: the core sets ours four times a second, and update_lamps() repaints
    // the game's when a lamp is handed back.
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
#if TCM
        pinAPI.led_color(n, c.r, c.g, c.b, 1, true);
#else
        Pinotar.led_color(n, c.r, c.g, c.b, 1);
#endif
        return true;
    }

    public static void LampRelease(string l) {
        string n = LampName(l);
        if (n == null) return;
#if TCM
        pinAPI.led_disable(n, 1, true);
#else
        Pinotar.led_disable(n);
#endif
        try { G.update_lamps(); } catch (Exception) { }
    }

#if TCM
    static coil CoilOf(string c) {
        string t = PadRuntime.Tok(c);
        if (coilControl.coils != null)
            foreach (var kv in coilControl.coils) if (PadRuntime.Tok(kv.Key) == t) return kv.Value;
        return null;
    }

    public static string CoilPulse(string c, int ms) {
        var k = CoilOf(c);
        if (k == null) return null;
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

    public static string AddBalls(int n) { G.trough.addMultiballs(n); return "trough.addMultiballs(" + n + ")"; }

    public static string BallSave(int secs, int balls) {
        if (balls > 1) { G.ballsavemode.startMBsave(secs); return "startMBsave " + secs + " s"; }
        return "start_standard_save " + secs + " s: " + G.ballsavemode.start_standard_save(secs);
    }

    public static void BallSaveOff(int secs) { }

    // PAD-2496: the seconds left of the game's own ball save (0: none runs), and that time set (0 ends it)
    static readonly System.Reflection.FieldInfo saveFrames = typeof(ballsaveMode).GetField("saveFrameCounter",
        System.Reflection.BindingFlags.NonPublic | System.Reflection.BindingFlags.Instance);
    public static double BallSaveLeft() {        // it counts 50 a second, its hidden grace on top
        var b = G.ballsavemode;
        return b == null || !b.standardSaveActive ? 0.0 : Math.Max(0.0, ((int)saveFrames.GetValue(b) - (int)G.lightGapGrace * 50) / 50.0);
    }
    public static void BallSaveSet(double secs) {
        if (secs > 0) G.ballsavemode.start_standard_save(secs);
        else if (G.ballsavemode.standardSaveActive) G.ballsavemode.disable_save();
    }
#else
    static Coil CoilOf(string c) {
        string t = PadRuntime.Tok(c);
        foreach (var kv in G.Coils) if (PadRuntime.Tok(kv.Key) == t) return kv.Value;
        return null;
    }

    public static string CoilPulse(string c, int ms) {
        var k = CoilOf(c);
        if (k == null) return null;
        k.pulse(ms > 0 ? Math.Min(ms, 50) : -1);
        return ms > 0 ? "pulse " + Math.Min(ms, 50) + " ms" : "pulse, its own";
    }

    // Pinotar's patter (on ms, off ms): the coil held at power of 32 until disable_coil
    public static string CoilHold(string c, int power) {
        var k = CoilOf(c);
        if (k == null) return null;
        Pinotar.patter(k.num, (byte)power, (byte)(32 - power));
        return "Pinotar.patter " + power + "/" + (32 - power) + " ms";
    }

    public static void CoilRelease(string c) { var k = CoilOf(c); if (k != null) Pinotar.disable_coil(k.num); }

    // as the game's own multiballs: a multiball save that keeps all but n balls in the trough, then
    // TriggerBallLaunch() (check_for_launch ejects the difference and the shooter lane autolaunches)
    public static string AddBalls(int n) {
        var bs = G.ballsavemode;
        int keep = G.trough.num_balls() - n;
        bs.enable_mb_save(n, 10.0);
        bs.TriggerBallLaunch();
        return "ballsavemode.enable_mb_save(" + n + ") + TriggerBallLaunch (" + keep + " kept in the trough)";
    }

    public static string BallSave(int secs, int balls) {
        // enable_mb_save takes the balls beyond the one in play (it keeps the rest in the trough)
        if (balls > 1) { G.ballsavemode.enable_mb_save(balls - 1, secs); return "enable_mb_save " + balls + " balls " + secs + " s"; }
        G.ballsavemode.enable_save(secs, 1);
        return "enable_save " + secs + " s";
    }

    public static void BallSaveOff(int secs) { if (G.ballsavemode.save_enabled) G.ballsavemode.disable_save(); }

    // PAD-2496: the seconds left of the game's own ball save (0: none runs), and that time set (0 ends it)
    static double saveOf;                        // the save's whole time; the game keeps no time left, so ours is counted
    static float saveSince;
    public static double BallSaveLeft() {
        var b = G.ballsavemode;
        if (b == null || !b.save_enabled || b.mb_save_enabled) { saveOf = 0.0; return 0.0; }
        if (saveOf != b.time) { saveOf = b.time; saveSince = PadTime.Now; }
        return Math.Max(0.0, saveOf - (PadTime.Now - saveSince));
    }
    public static void BallSaveSet(double secs) {
        if (G.ballsavemode.save_enabled) G.ballsavemode.disable_save();
        if (secs > 0) G.ballsavemode.enable_save(secs, 1);
    }
#endif

    // ---- balls and game modes (PAD-1424 start rules)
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
#if TCM
    public static int Player() { return HasPlayers() ? G.getCurrentPlayerIndex() : 0; }
    static global::Player Up() {
        if (!HasPlayers()) return null;
        int i = G.getCurrentPlayerIndex();
        return i >= 0 && i < G.players.Count ? G.players[i] : null;
    }
    public static void NoExtra() { var p = Up(); if (p != null) p.extra_balls = 0; }      // PAD-2367
    public static int ExtraBallsLeft() { var p = Up(); return p == null ? 0 : p.extra_balls; }
    public static int ExtraBallsAwarded() { var p = Up(); return p == null ? -1 : p.extra_balls; }
    public static int BallsInPlay() { return HasPlayers() ? G.getBallsInPlay() : -1; }

    // Texas Chainsaw adds a game mode to _modes while it runs and takes it out when it is done
    public static List<string> RunningModes() {
        var o = new List<string>();
        foreach (var m in G._modes)
            if (m != null && m != hook) {        // the always-on ones never leave: never "ended"
                o.Add(m.GetType().Name);
                if (!string.IsNullOrEmpty(m.Name)) o.Add(m.Name);
            }
        return o;
    }
#else
    public static int Player() { return HasPlayers() ? Math.Max(0, G.getCurrentPlayer() - 1) : 0; }
    // one count for the game (extraballMode.extraballs): what the player up has to play
    public static void NoExtra() { var e = G.extraballmode; if (e != null) e.extraballs = 0; }      // PAD-2367
    public static int ExtraBallsLeft() { var e = G.extraballmode; return e == null ? 0 : e.extraballs; }
    public static int ExtraBallsAwarded() { var e = G.extraballmode; return HasPlayers() && e != null ? e.extraballs : -1; }
    public static int BallsInPlay() { return HasPlayers() && G.trough != null ? G.trough.BallsInPlay() : -1; }

    // Halloween and Ultraman keep every mode in _modes; a game mode says it runs with a flag of
    // its own (modeStarted, mb_started, incidental_running ...), read by reflection
    static readonly string[] RunFlags = { "modeStarted", "modestarted", "mb_started", "hedge_mb_started", "incidental_running",
        "IsCaptureMultiballRunning" };
    static readonly Dictionary<Type, MemberInfo[]> flags = new Dictionary<Type, MemberInfo[]>();

    static bool Runs(Mode m) {
        MemberInfo[] fs;
        var t = m.GetType();
        if (!flags.TryGetValue(t, out fs)) {
            var l = new List<MemberInfo>();
            foreach (var n in RunFlags) {
                var f = t.GetField(n, BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic);
                if (f != null && f.FieldType == typeof(bool)) { l.Add(f); continue; }
                var pr = t.GetProperty(n, BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic);
                if (pr != null && pr.PropertyType == typeof(bool) && pr.CanRead) l.Add(pr);
            }
            flags[t] = fs = l.ToArray();
        }
        foreach (var f in fs) {
            object v = f is FieldInfo ? ((FieldInfo)f).GetValue(m) : ((PropertyInfo)f).GetValue(m, null);
            if (v is bool && (bool)v) return true;
        }
        return false;
    }

    public static List<string> RunningModes() {
        var o = new List<string>();
        foreach (var m in G._modes)
            if (m != null && m != hook && Runs(m)) {
                o.Add(m.GetType().Name);
                if (!string.IsNullOrEmpty(m.Name)) o.Add(m.Name);
            }
        return o;
    }
#endif

    public static long PlayerScore() {
        if (!HasPlayers()) return 0;
#if TCM
        return G.getPlayerScore(G.getCurrentPlayer());
#else
        return G.Score();
#endif
    }

    public static void Award(long ask) {
#if TCM
        G.addScore((int)Math.Min(ask, int.MaxValue), 0.0, true);
#else
        G.Score(ask, true);
#endif
    }

    public static string ScoreNote() {
#if TCM
        return "addScore(amount, 0, notValidForComboBet), playfield multiplier " + G.playfieldMultiplier;
#else
        return "Score(amount, force)";
#endif
    }

    // the callouts: audioVoiceFiles.clips (key -> AudioClip, loaded from the assets' voice wavs)
    static Hashtable Clips() { return audioVoiceFiles.clips; }

    public static Dictionary<string, string> Voices() {
        var d = new Dictionary<string, string>();
        var c = Clips();
        if (c == null) return d;
        if (paths == null) paths = WavPaths();
        foreach (var k in c.Keys) {
            string key = Convert.ToString(k), p;
            if (string.IsNullOrEmpty(key)) continue;
            d[key] = paths.TryGetValue(key, out p) ? p : key;
        }
        return d;
    }

    // key -> the wav's path under the game's assets folder (/game/code/assets), for the port report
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
        var c = Clips();
        var clip = c != null && c.ContainsKey(name) ? c[name] as AudioClip : null;
        if (clip == null) { how = null; return null; }
        float t = audioHelper.playVoice(name);
        how = "(" + clip.name + ", " + clip.length.ToString("0.00") + " s) played with audioHelper.playVoice (" + t.ToString("0.00") + ")";
        return clip.name;
    }

    // PAD-2367: a coil's number on the board, and the depth of the game's own dip under callouts (its settings stay)
#if TCM
    public static int CoilNumber(string c) { var k = CoilOf(c); return k == null ? -1 : k.getIndex(); }
    static float dipWas = -1f;
    static bool dipOn;
    public static void Duck(float keep) {
        var sm = audioHelper.manager;
        if (sm == null) return;
        if (keep >= 0f) {
            if (dipWas < 0f) { dipWas = sm.duckLevel; dipOn = sm.duckEnabled; }
            sm.duckEnabled = true; sm.duckLevel = keep;
        } else if (dipWas >= 0f) { sm.duckEnabled = dipOn; sm.duckLevel = dipWas; dipWas = -1f; }
    }
#else
    public static int CoilNumber(string c) { var k = CoilOf(c); return k == null ? -1 : k.num; }
    public static void Duck(float keep) {                    // it fades to a tenth: that fade gets our depth
        var sm = audioHelper.manager;
        if (sm == null || keep < 0f || sm.last_music_volume <= 0f) return;
        if (Mathf.Abs(sm.targetMusicVolume - sm.last_music_volume * 0.1f) < 0.0005f)
            sm.targetMusicVolume = sm.last_music_volume * Mathf.Clamp(keep, 0.001f, 1f);
    }
#endif

    // PAD-2488, quiet hours: the game's master volume as it is now (0 to 20), how loud that is,
    // and the one method every message to the board goes through
    public static float QuietCurve(float v) { return v; }
#if TCM
    public static float QuietVolume() { return (float)SoundManager.volume; }
    public static MethodInfo QuietSend() { return typeof(Warden).GetMethod("warden_send", new[] { typeof(byte[]) }); }
    public static void QuietPass(byte[] cmd) { Warden.warden_send(cmd); }
    public static int QuietFires(byte[] cmd) { return PadQuiet.WardenFires(cmd); }
#else
    public static float QuietVolume() { return (float)SoundManager.volumeAs1To20; }
    public static MethodInfo QuietSend() { return typeof(Pinotar).GetMethod("pinotar_send", new[] { typeof(byte[]) }); }
    public static void QuietPass(byte[] cmd) { Pinotar.pinotar_send(cmd); }
    // 3C, what to do, a tag, the coil: 23 fires it, 18 holds it (22 lets go)
    public static int QuietFires(byte[] c) { return c.Length > 3 && c[0] == 60 && (c[1] == 23 || c[1] == 18) ? c[3] : -1; }
#endif

    public static AudioSource VoiceChannel() { var g = G; return g != null && g.soundmanager != null ? g.soundmanager.voice_channel : null; }

    // PAD-2138: the game's colour writes to its LED boards, remapped for the operator's Color Blind row (Unity's
    // main thread).
#if TCM
    // Texas Chainsaw: pinAPI's four colour senders.
    static readonly Dictionary<string, Detour> ac = new Dictionary<string, Detour>();
    public static string AccessHook() {
        Type B = typeof(byte), O = typeof(bool);
        var got = new List<string>();
        Ac(got, "led_color_send", "AcSet", B, B, B, B, B, O);
        Ac(got, "pulseLightSend", "AcPulse", B, B, B, B, B, B, O);
        Ac(got, "blinkLightSend", "AcBlink", B, B, B, B, B, B, O);
        Ac(got, "set_all_leds", "AcAll", B, B, B, O);
        return PadAccess.Got(got);
    }
    static void Ac(List<string> got, string name, string ours, params Type[] args) {
        var d = PadAccess.Hook(typeof(pinAPI), name, args, ours, got);
        if (d != null) ac[name] = d;
    }
    static void AcSet(byte w, byte r, byte g, byte b, byte n, bool o) { PadAccess.Colour(w, ref r, ref g, ref b); PadAccess.Pass(ac["led_color_send"], () => pinAPI.led_color_send(w, r, g, b, n, o)); }
    static void AcPulse(byte w, byte r, byte g, byte b, byte sp, byte n, bool o) { PadAccess.Colour(w, ref r, ref g, ref b); PadAccess.Pass(ac["pulseLightSend"], () => pinAPI.pulseLightSend(w, r, g, b, sp, n, o)); }
    static void AcBlink(byte w, byte r, byte g, byte b, byte sp, byte n, bool o) { PadAccess.Colour(w, ref r, ref g, ref b); PadAccess.Pass(ac["blinkLightSend"], () => pinAPI.blinkLightSend(w, r, g, b, sp, n, o)); }
    static void AcAll(byte r, byte g, byte b, bool o) { PadAccess.Colour("all", ref r, ref g, ref b); PadAccess.Pass(ac["set_all_leds"], () => pinAPI.set_all_leds(r, g, b, o)); }
#else
    // Halloween and Ultraman: every message to the board goes through Pinotar.pinotar_send.  The colour ones
    // (3C cmd tag led r g b ...) and the light-show frames (3C 3E FB part, then 20 r g b) are remapped in a copy;
    // the game's own array is left as it is.
    static Detour acSend;
    public static string AccessHook() {
        var got = new List<string>();
        acSend = PadAccess.Hook(typeof(Pinotar), "pinotar_send", new[] { typeof(byte[]) }, "AcSend", got);
        return PadAccess.Got(got);
    }
    static void AcSend(byte[] cmd) {
        byte[] c = cmd;
        if (PadAccess.Cvd != 0 && cmd != null && cmd.Length >= 7 && cmd[0] == 0x3C) {
            int k = cmd[1];
            if (k == 0x3E && cmd[2] == 0xFB) {
                for (int i = 4, led = cmd[3] * 20; i + 2 < cmd.Length; i += 3, led++) c = AcAt(cmd, c, i, led);
            } else if ((k >= 0x30 && k <= 0x33) || k == 0x36 || k == 0x37)
                c = AcAt(cmd, c, 4, cmd[3]);
        }
        PadAccess.Pass(acSend, () => Pinotar.pinotar_send(c));
    }
    static byte[] AcAt(byte[] cmd, byte[] c, int i, int led) {
        byte r = c[i], g = c[i + 1], b = c[i + 2];
        PadAccess.Colour(led, ref r, ref g, ref b);
        if (r == c[i] && g == c[i + 1] && b == c[i + 2]) return c;
        if (c == cmd) c = (byte[])cmd.Clone();
        c[i] = r; c[i + 1] = g; c[i + 2] = b;
        return c;
    }
#endif
    public static List<AudioSource> MusicSources() {
        var sm = audioHelper.manager;
        if (sm == null) return new List<AudioSource>();
#if TCM
        return sm.music_channel != null ? new List<AudioSource>(sm.music_channel) : new List<AudioSource>();
#else
        return new List<AudioSource> { sm.MusicSource };
#endif
    }

    public static List<string> Lamps() {
        var l = new List<string>();
        if (LightConfig.lights != null)
            foreach (var k in LightConfig.lights.Keys) l.Add(Convert.ToString(k));
        l.Sort(StringComparer.Ordinal);
        return l;
    }

    public static List<string> GameModes() {
        var l = G._modes.Where(m => m != null && m != hook).Select(m => m.Name ?? m.GetType().Name).ToList();
        l.AddRange(MadeWhenStarted().Where(n => !l.Contains(n)));
        return l;
    }

    public static List<string> ModeClasses() {
        return G._modes.Where(m => m != null && m != hook).Select(m => m.GetType().Name)
                       .Concat(MadeWhenStarted()).Distinct().OrderBy(x => x).ToList();
    }

#if TCM
    // PAD-2042: Texas Chainsaw makes its game modes (the door modes, the store, mystery, the gas station,
    // the bonus ball ...) when they start, so they are not in _modes yet: the game's own Mode classes,
    // menus aside, that are not there
    public static List<string> MadeWhenStarted() {
        var have = new HashSet<Type>(G._modes.Where(m => m != null).Select(m => m.GetType()));
        return typeof(Mode).Assembly.GetTypes()
            .Where(t => t.IsSubclassOf(typeof(Mode)) && !t.IsAbstract && !have.Contains(t)
                        && !t.Name.StartsWith("menu", StringComparison.OrdinalIgnoreCase)
                        && t.GetConstructor(new[] { typeof(pinballController) }) != null)
            .Select(t => t.Name).OrderBy(x => x).ToList();
    }
#else
    public static List<string> MadeWhenStarted() { return new List<string>(); }
#endif

    public static List<string> ScoreTags() { return new List<string>(); }
    public static List<string> ModeTags() { return new List<string>(); }
    // ---- PAD-2580: what chat's vote needs from the game (PadChat.cs) ----
    static readonly string[] ChatButtons = { "leftFlipper", "rightFlipper", "leftUpperFlipper", "rightUpperFlipper" };
    public static void ChatLights() { ChatLamps.Arm(); }
    public static bool ChatLightsOk() { return ChatLamps.Armed; }
#if TCM
    // its playfield multiplier is held at 1 for the call; the score's own number is an int
    public static void ChatPoints(long points) {
        var x = G.playfieldMultiplier;
        G.playfieldMultiplier = 1;
        try {
            while (points != 0) {
                int n = (int)Math.Max(-2000000000L, Math.Min(2000000000L, points));
                G.addScore(n, 0.0, true);
                points -= n;
            }
        } finally { G.playfieldMultiplier = x; }
    }

    public static bool ChatExtraOk() { return G.extra_balls_enabled && G.machinemode != null && Up() != null; }
    public static bool ChatExtra() {
        var p = Up();
        int was = p.extra_balls;
        p.extra_ball_lit++;                                      // getExtraBall takes a lit one
        G.machinemode.getExtraBall(true);
        return p.extra_balls > was;
    }

    // the left buttons work the right side's flippers and the other way round
    public static bool ChatCross(bool on, bool playing) {
        string io = pinAPI.getIOSystemName();
        if (io != "warden" && io != "pinotaur") return false;
        if (!on && io == "warden") { G.flippermode.disable_flippers(); if (playing) G.flippermode.enable_flippers(); return true; }
        string[] high = { "leftflipperhigh", "rightflipperhigh", "upperflipper_left", "upperflipper_right" },
                 low = { "leftflipperlow", "rightflipperlow", "upperflipper_left_low", "upperflipper_right_low" },
                 eos = { "left_eos", "right_eos", "upper_left_eos", "upper_right_eos" };
        if (io == "warden") Warden.disable_flippers(); else Pinotar.flipper_enable(0);
        for (int i = 0; i < 4; i++) {
            byte b = SwitchConfig.getSwitchNumber(ChatButtons[on ? i ^ 1 : i]), h = coilControl.getNumber(high[i]);
            if (io == "warden") Warden.configure_flipper(b, h, coilControl.getNumber(low[i]), SwitchConfig.getSwitchNumber(eos[i]));
            else Pinotar.attachFlipperButton(b, h);
        }
        if (io == "pinotaur" && playing) Pinotar.flipper_enable(1);
        return true;
    }

    // the lamps are on the board pinAPI.RGBsystem names: 10 the Pinotaur, 20 the Warden
    static bool LampsOnPinotaur() { return pinAPI.RGBsystem == 10; }
    public static MethodInfo ChatSend() {
        return LampsOnPinotaur() ? typeof(Pinotar).GetMethod("pinotar_send", new[] { typeof(byte[]) }) : QuietSend();
    }
    public static void ChatPass(byte[] cmd) { if (LampsOnPinotaur()) Pinotar.pinotar_send(cmd); else Warden.warden_send(cmd); }
    public static byte[] ChatBlack(byte lamp, bool over) { return new byte[] { 62, (byte)(over ? 199 : 198), lamp, 1, 0, 0, 0 }; }
    public static bool ChatDark(bool on) { return ChatLamps.Dark(on); }
#else
    public static void ChatPoints(long points) { G.Score(points, true); }

    // with EXTRA BALLS set to OFF the game pays points for one
    public static bool ChatExtraOk() {
        return G.extraballmode != null && G.machine_standard != null && G.machine_standard.extra_balls != null
               && Convert.ToString(G.machine_standard.extra_balls.value) != "OFF";
    }
    public static bool ChatExtra() {
        int was = G.extraballmode.extraballs;
        G.collect_extraball(true);
        return G.extraballmode.extraballs > was;
    }

    // the board holds which button works which flipper: left lower, right lower, left upper, right upper
    static readonly byte[] ChatBtn = { 81, 80, 83, 82 }, ChatCoil = { 19, 14, 0, 2 };
    public static bool ChatCross(bool on, bool playing) {
        Pinotar.flipper_enable(0);
        for (int i = 0; i < 4; i++) {
            byte coil = ChatCoil[on ? i ^ 1 : i];
            if (coil == 2 && G.flippermode != null && !G.flippermode.upper_right_enabled) coil = 255;      // the game has it off
            Pinotar.attachFlipperButton(ChatBtn[i], coil);
        }
        if (playing) Pinotar.flipper_enable(1);
        return true;
    }

    public static MethodInfo ChatSend() { return QuietSend(); }
    public static void ChatPass(byte[] cmd) { Pinotar.pinotar_send(cmd); }
    public static byte[] ChatBlack(byte lamp, bool over) { return null; }       // the Warden board's
    public static bool ChatDark(bool on) {
        if (!ChatLamps.Dark(on)) return false;
        if (!on) G.update_lamps();
        return true;
    }
#endif
}
}
