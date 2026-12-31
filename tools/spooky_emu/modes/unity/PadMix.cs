// PadMix.cs - what a mode does to the ball and the game's sound while it runs (PAD-2367; MODES.md):
//   game_sounds   the channels it refuses are faded out over 0.3 s and muted, so a game waiting for a callout to end
//                 still sees it end.  The game's music and what PAD plays are left alone; a callout the mode itself asks
//                 the game for is heard.
//   music_duck    how much of the music is kept under a callout: the game's own dip with another depth (Glue.Duck).
//   hold_ball     padgate.c keeps every eject the game asks for, the last per coil, and they go when the ball is let go.
//   auto_launch   while a multiball mode runs a ball resting in a shooter lane is launched; "no" makes it wait for the
//                 launch button.
using System;
using System.Collections.Generic;
using System.Linq;
using UnityEngine;

namespace PadModes {

public static class Mix {
    const float Fade = 0.3f, HoldMax = 60f, Rest = 0.5f, Again = 2.5f, Slow = 10f, RestOwn = 15f;

    // ---- the mode file ----
    // null = everything is heard, else the channels heard. These games play fanfares as effects: both words are one.
    static HashSet<string> Channels(string v) {
        var w = (v ?? "").ToLowerInvariant().Split(new[] { ' ', ',', '\t' }, StringSplitOptions.RemoveEmptyEntries);
        if (w.Length == 0 || w.Contains("all")) return null;
        var o = new HashSet<string>();
        if (w.Contains("speech")) o.Add("speech");
        if (w.Contains("fx") || w.Contains("fanfare")) o.Add("fx");
        return o;
    }

    // -1 the game's own dip, else the share of the music kept under a callout
    static float Share(string v) {
        v = (v ?? "").Trim().ToLowerInvariant();
        int n;
        if (v == "light") return 0.708f;
        if (v == "none") return 1f;
        return int.TryParse(v, out n) ? Mathf.Clamp01(n / 100f) : -1f;
    }

    public static void Read(CMode m) {
        m.Heard0 = Channels(m.Get("game_sounds", "all"));
        m.Duck0 = Share(m.Get("music_duck", "game"));
        m.HoldBall = m.Get("hold_ball", "no").Trim().ToLowerInvariant() == "yes";
        bool no = m.Get("auto_launch", "yes").Trim().ToLowerInvariant() == "no";
        m.Launch = m.MbBalls > 0 && !no;
        m.NoLaunch = m.MbBalls > 0 && no;
    }

    // a run starts with what its file says, before anything of its own is heard or asks for a ball
    public static void Started(PadRuntime r, CMode m) {
        m.Heard = m.Heard0;
        m.Duck = m.Duck0;
        if (m.HoldBall) Hold(r, m);
    }

    public static void Ended(CMode m) { if (by == m) LetGo("the mode ended"); }

    public static void Tick(PadRuntime r, bool playing) {
        Sounds(r);
        if (by != null) {
            if (!playing) LetGo("the ball is over");
            else if (PadVideo.Any()) LetGo("a video mode plays");
            else if (PadTime.Now - heldAt > HoldMax) LetGo((int)HoldMax + " s is the longest");
        }
        LaunchTick(r, playing);
    }

    // the running mode that started last and asks for something of its own; null: the game's own ways
    static CMode Asked(PadRuntime r, Func<CMode, bool> asks) {
        CMode best = null;
        foreach (var m in r.All) if (m.Running && !m.Carried && asks(m) && (best == null || m.StartedAt >= best.StartedAt)) best = m;
        return best;
    }

    // ------------------------------------------------------------------ game_sounds
    class Down { public string Kind; public float Volume, At; public bool Muted, Was; }
    static readonly Dictionary<AudioSource, Down> down = new Dictionary<AudioSource, Down>();
    static readonly List<string> mine = new List<string>();     // the clips of callouts a mode of ours asked for
    static HashSet<string> heard;                                // what holds now
    static float scanAt, clock;

    // a callout the mode asks the game for: heard though the game's own are not
    public static void Mine(string clip) {
        if (string.IsNullOrEmpty(clip)) return;
        mine.Remove(clip);
        mine.Add(clip);
        if (mine.Count > 32) mine.RemoveAt(0);
    }

    static bool MineOn(AudioSource voice) { return voice != null && voice.clip != null && mine.Contains(voice.clip.name); }

    static void Sounds(PadRuntime r) {
        clock += Time.unscaledDeltaTime;
        var by = Asked(r, m => m.Heard != null);
        var was = heard;
        heard = by == null ? null : by.Heard;
        bool changed = (was == null) != (heard == null) || (was != null && !was.SetEquals(heard));
        if (changed) {
            Loader.Log(by == null ? "the game's sounds are back" : by.Name + ": the game's " + string.Join(" and ",
                new[] { "speech", "fx" }.Where(k => !heard.Contains(k)).ToArray()) + " sounds are down (game_sounds)");
        }
        var voice = Glue.VoiceChannel();
        if (heard != null && (changed || clock - scanAt >= 0.05f)) {
            scanAt = clock;
            var music = Glue.MusicSources();
            foreach (var s in UnityEngine.Object.FindObjectsOfType<AudioSource>()) {
                if (down.ContainsKey(s) || music.Contains(s) || s.gameObject.name.StartsWith("Pad", StringComparison.Ordinal)) continue;
                string kind = s == voice ? "speech" : "fx";
                if (heard.Contains(kind)) continue;
                // one that came after the mode started is quiet from its first sample; one already playing fades
                down[s] = new Down { Kind = kind, Volume = s.volume, At = changed && s.isPlaying ? clock : clock - Fade, Was = s.mute };
            }
        }
        if (down.Count > 0) {
            List<AudioSource> gone = null;
            foreach (var kv in down) {
                var s = kv.Key; var d = kv.Value;
                if (s == null || heard == null || heard.Contains(d.Kind)) {
                    if (s != null) { if (d.Muted) s.mute = d.Was; else s.volume = d.Volume; }
                    (gone ?? (gone = new List<AudioSource>())).Add(s);
                    continue;
                }
                if (s == voice && MineOn(s)) {               // ours is on the game's voice channel: heard
                    if (d.Muted) { s.mute = d.Was; d.Muted = false; }
                    d.At = clock - Fade;
                    d.Volume = s.volume;
                    continue;
                }
                float left = 1f - (clock - d.At) / Fade;
                if (left > 0f) s.volume = d.Volume * left;
                else {
                    if (!d.Muted) s.volume = d.Volume;
                    d.Muted = true;
                    if (!s.mute) s.mute = true;
                }
            }
            if (gone != null) foreach (var s in gone) down.Remove(s);
        }
        Dip(r, voice);
    }

    // ------------------------------------------------------------------ music_duck
    static bool dipping;
    static float ownLevel = 1f;

    static void Dip(PadRuntime r, AudioSource voice) {
        var by = Asked(r, m => m.Duck >= 0f);
        float keep = by == null ? -1f : by.Duck;
        bool silent = heard != null && !heard.Contains("speech") && !MineOn(voice);
        if (silent) keep = 1f;                               // no dip under a callout nobody hears
        if (keep >= 0f || dipping) {
            if (by != null && !dipping) Loader.Log(by.Name + ": " + Mathf.RoundToInt(by.Duck * 100f) + "% of the music is kept under a callout (music_duck)");
            if (keep < 0f) Loader.Log("the game's own dip under callouts is back");
            dipping = keep >= 0f;
            try { Glue.Duck(keep); } catch (Exception e) { Loader.Log("music_duck: " + e.Message); }
        }
        bool talking = voice != null && voice.isPlaying && !silent;      // the mode's own music, by the same depth
        float want = by != null && talking ? by.Duck : 1f;
        if (ownLevel != want) {
            ownLevel = Mathf.MoveTowards(ownLevel, want, Time.unscaledDeltaTime / (want < ownLevel ? 0.15f : 0.5f));
            Files.MusicLevel(ownLevel);
        }
    }

    // ------------------------------------------------------------------ the launch coils
    class Lane { public int Sw; public string Coil; public int Num; public float Since, Next; public int Tries; }
    static List<Lane> lanes;
    static int button = -1;
    static bool blocked;
    static float openUntil;
    static bool pressed;

    static readonly string[][] Named = {
        new[] { "left_shooter_lane", "left_auto_launcher" }, new[] { "right_shooter_lane", "right_auto_launcher" },
        new[] { "lower_pf_launch_lane", "lower_pf_auto_launcher" }, new[] { "shooter_lane", null }, new[] { "shooter", null } };

    static List<Lane> Lanes() {
        if (lanes != null) return lanes;
        var coils = Glue.CoilNames();
        if (coils.Count == 0) return new List<Lane>();       // the game has not made them yet
        lanes = new List<Lane>();
        string any = null;
        foreach (var w in new[] { "launch", "autofire", "auto_launch", "autolaunch", "auto_plunger", "autoplunger", "plunger" })
            if (any == null) any = coils.FirstOrDefault(c => PadRuntime.Tok(c) == w);
        foreach (var p in Named) {
            int sw = PadRuntime.FindSwitch(p[0]);
            if (sw < 0) sw = PadRuntime.FindSwitch(p[0].Replace("_", " "));
            string coil = p[1] == null ? any : coils.FirstOrDefault(c => PadRuntime.Tok(c) == p[1]);
            if (sw < 0 || coil == null || lanes.Any(l => l.Sw == sw)) continue;
            lanes.Add(new Lane { Sw = sw, Coil = coil, Num = Glue.CoilNumber(coil) });
        }
        foreach (var w in new[] { "launch_button", "launchbutton", "launch button" })
            if (button < 0) button = PadRuntime.FindSwitch(w);
        Loader.Log("shooter lanes: " + (lanes.Count == 0 ? "none found" : string.Join(", ",
            lanes.Select(l => Glue.SwitchName(l.Sw) + " -> " + l.Coil + " (coil " + l.Num + ")").ToArray())) +
            (button >= 0 ? "; launch button " + Glue.SwitchName(button) : "; no launch button"));
        return lanes;
    }

    static void Block(PadRuntime r, bool on) {
        if (on == blocked) return;
        blocked = on;
        if (PadVideo.Gate(r)) foreach (var l in Lanes()) PadVideo.GateBlock(l.Num, on);
    }

    // PAD-2743: the ball a mode's ball save gave back is the player's to launch: from the save until it has left the lane
    // (or 15 s with no ball seen there)
    static float saveHandAt = -1f;
    static bool saveHandIn;
    public static void SaveHand() { saveHandAt = PadTime.Now; saveHandIn = false; }
    static bool SaveHandTick() {
        if (saveHandAt < 0f) return false;
        bool there = Lanes().Any(l => Glue.SwitchHeld(l.Sw));
        if (there && !saveHandIn) { saveHandIn = true; Loader.Log("ball save: the ball waits in the lane for the player"); }
        else if (!there && (saveHandIn || PadTime.Now - saveHandAt > 15f)) {
            Loader.Log("ball save: " + (saveHandIn ? "the player launched it" : "no ball was seen in the lane"));
            saveHandAt = -1f;
        }
        return saveHandAt >= 0f;
    }

    static void LaunchTick(PadRuntime r, bool playing) {
        var go = Asked(r, m => m.Launch) ?? Practice.Draining;      // the last ball, its flippers off: nothing keeps it here
        var no = Asked(r, m => m.NoLaunch);
        bool save = SaveHandTick() && go == null;
        if (go == null && no == null && !blocked && !save) return;
        float now = PadTime.Now;
        bool wait = playing && (no != null || save) && go == null && button >= 0;
        if ((go != null || no != null || save) && Lanes().Count == 0) return;
        if (no != null && go == null && !blocked && by == null && now >= openUntil && playing)
            Loader.Log(no.Name + (button >= 0 ? ": the balls wait for the launch button (auto_launch = no)"
                                              : ": auto_launch = no: this game has no launch button, the balls are not kept back"));
        bool down = button >= 0 && Glue.SwitchHeld(button);
        if (wait && by == null && down && !pressed) {
            var l = Lanes().FirstOrDefault(x => Glue.SwitchHeld(x.Sw));
            if (l != null) {
                openUntil = now + 1f;
                Block(r, false);
                Loader.Log((no != null ? no.Name : "ball save") + ": the launch button: " + l.Coil + " " + Glue.CoilPulse(l.Coil, 0));
            }
        }
        pressed = down;
        Block(r, by != null || (wait && now >= openUntil));
        if (go == null || !playing || by != null || PadVideo.Any()) {
            foreach (var l in Lanes()) l.Since = 0f;
            return;
        }
        foreach (var l in Lanes()) {
            if (!Glue.SwitchHeld(l.Sw)) {
                if (l.Tries > 0) Loader.Log(go.Name + ": the ball left the shooter lane");
                l.Since = 0f; l.Tries = 0;
                continue;
            }
            if (l.Since == 0f) { l.Since = now; l.Next = now + (Practice.DrainingOwn ? RestOwn : Rest); }      // PAD-2747: some of the game's own modes keep a ball there for up to 8 s
            if (now < l.Next) continue;
            l.Tries++;
            l.Next = now + (l.Tries < 4 ? Again : Slow);
            string how = Glue.CoilPulse(l.Coil, 0);
            if (l.Tries <= 4) Loader.Log(go.Name + ": a ball in the shooter lane launched (" + l.Coil + " " + how + ", try " + l.Tries + ")");
        }
    }

    // ------------------------------------------------------------------ hold_ball
    static CMode by;                                             // the mode holding the balls
    static float heldAt;
    public static bool Holding { get { return by != null; } }
    static readonly string[] Pass = { "flip", "sling", "pop", "bumper", "shaker", "knocker", "bell", "motor", "light",
        "lamp", "flash", "led", "topper" };

    public static void Hold(PadRuntime r, CMode m) {
        if (by != null || PadVideo.Any()) return;
        if (!PadVideo.Gate(r) || !PadVideo.CanHold) { Loader.Log(m.Name + ": hold_ball: this card's padunity.so cannot hold the balls"); return; }
        by = m;
        heldAt = PadTime.Now;
        Block(r, true);
        foreach (var c in Glue.CoilNames()) {
            string n = PadRuntime.Tok(c);
            PadVideo.GatePass(Glue.CoilNumber(c), n == "gi" || Pass.Any(w => n.Contains(w)));
        }
        PadVideo.GateOn(2);
        Glue.SearchPause(true);
        Loader.Log(m.Name + ": every ball is held: the game's ejects wait (hold_ball)");
    }

    public static void LetGo(string why) {
        if (by == null) return;
        var m = by;
        by = null;
        PadVideo.GateOn(0);
        foreach (var l in Lanes()) PadVideo.GateBlock(l.Num, false);
        blocked = false;
        var kept = PadVideo.GateKept();
        foreach (int c in kept) PadVideo.GateKick(c);
        Glue.SearchPause(false);
        Loader.Log(m.Name + ": the balls are let go after " + (PadTime.Now - heldAt).ToString("0.0") + " s (" + why +
            "); ejects sent now: " + (kept.Count == 0 ? "none" : string.Join(", ", kept.Select(c => "coil " + c).ToArray())));
    }

    // ------------------------------------------------------------------ the blocks' three
    public static void BHold(PadRuntime r, CMode m, bool on) {
        if (!on) { if (by == m) LetGo("its blocks let them go"); }
        else if (m.Running) Hold(r, m);
    }
    public static void BHeard(CMode m, bool every) { m.Heard = every ? null : new HashSet<string>(); }
    public static void BDuck(CMode m, int keep) { m.Duck = Mathf.Clamp01(keep / 100f); }
}

}
