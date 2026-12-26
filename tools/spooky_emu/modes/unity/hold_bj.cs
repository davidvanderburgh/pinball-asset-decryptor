// hold_bj.cs - PAD-2487: where Beetlejuice starts its own modes, for PadHold.cs.  Each start asks a "may it start now"
// of the game's own, which already says no while another of its modes runs: it says no while ours runs too.
using System;
using System.Collections.Generic;
using System.Linq;
using System.Reflection;
using System.Text.RegularExpressions;

namespace PadModes {

public static class GameDoors {
    static readonly BindingFlags All = BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic;
    // It's Showtime! and the others share the shot, and one gate alone would leave the ball on the magnet
    static readonly Door Bj = new Door("the Beetlejuice shot", new[] { "OTHO'S SEANCE", "INFERNO ROOM", "AS SEEN ON TV",
        "CHARADES", "GRAVE DIG", "SINGING IN THE STAIRWELL", "'TIL DEATH", "HEAD SHRINK", "BEETLE SNAKE", "DAY-O DINNER",
        "IT'S SHOWTIME!" });
    static readonly Door Juno = new Door("Juno's scoop", new[] { "NoFeet", "MEDDLING REMODELING", "SCARE THE DEETZ",
        "GHOSTS IN SHEETS" });
    static readonly Door Worm = new Door("the sandworm", new[] { "SANDWORM MULTIBALL", "HUNGRY HUNGRY SANDWORMS", "GUT PUNCH",
        "WALK WITH RHYTHM", "SHARP SHOOTER" });
    static readonly Door Coffin = new Door("the mystery scoop", new[] { "MYSTERY AWARD", "SHOOTING GALLERY" });
    static readonly Door Fly = new Door("the handbook", new[] { "FlySwat" });
    static readonly Door Couch = new Door("the couch", new[] { "NOW SERVING MULTIBALL" });
    static Detour bj, showtime, juno, worm, coffin, fly, couch;

    public static void Make() {
        foreach (var d in new[] { Bj, Juno, Worm, Coffin, Fly, Couch }) PadHold.Add(d);
        bj = Get(typeof(BJModeQualificationMode), "can_start_bj_mode", "BjMode");
        showtime = Get(typeof(QualifyingShowtimeMultiball), "canStartMode", "Showtime");
        juno = Get(typeof(JunoModeQualificationMode), "isJunoModeStartAllowed", "JunoMode");
        worm = Get(typeof(SandwormSlumberMode), "sandworm_start_allowed", "Sandworms");
        coffin = Get(typeof(MysteryAwardMode), "is_mystery_collect_allowed", "Mystery");
        couch = Get(typeof(QualifyingCouchLock), "CouchLockIsQualified", "CouchLock");
        fly = PadHold.Hook(flyMi, typeof(GameDoors), "FlyStart");
    }

    static Detour Get(Type t, string prop, string ours) {
        return PadHold.Hook(t.GetProperty(prop, All).GetGetMethod(true), typeof(GameDoors), ours);
    }

    static bool Ask(Detour d, Func<bool> game) { bool o = false; d.Call(() => o = game()); return o; }

    static bool BjMode(BJModeQualificationMode m) { return !PadHold.Held(Bj) && Ask(bj, () => m.can_start_bj_mode); }
    // a no here also makes the game's StartAMode kick the ball back out of the right orbit
    static bool Showtime(QualifyingShowtimeMultiball m) { return !PadHold.Held(Bj) && Ask(showtime, () => m.canStartMode); }
    static bool JunoMode(JunoModeQualificationMode m) { return !PadHold.Held(Juno) && Ask(juno, () => m.isJunoModeStartAllowed); }
    static bool Sandworms(SandwormSlumberMode m) { return !PadHold.Held(Worm) && Ask(worm, () => m.sandworm_start_allowed); }
    static bool Mystery(MysteryAwardMode m) { return !PadHold.Held(Coffin) && Ask(coffin, () => m.is_mystery_collect_allowed); }

    // the couch still takes its first two balls: only the one that starts the multiball waits
    static bool CouchLock(QualifyingCouchLock m) {
        return !(QualifyingCouchLock.VirtualCouchBallsLocked == 2 && PadHold.Held(Couch)) && Ask(couch, () => m.CouchLockIsQualified);
    }

    static readonly MethodInfo flyMi = typeof(BaseMode).GetMethod("CanStartFlySwatMagnaSave", All);
    static bool FlyStart(BaseMode m) { return !PadHold.Held(Fly) && Ask(fly, () => (bool)flyMi.Invoke(m, null)); }

    // the titles have text sizes in them; the mystery award's mode is on all game long
    public static List<string> Running() {
        var o = new List<string>();
        foreach (var m in Modes.modes.Values)
            if (m != null && m.active && m.mode != PadRuntime.ModeId && !(m is MysteryAwardMode)) {
                o.Add(m.GetType().Name);
                if (!string.IsNullOrEmpty(m.title)) o.Add(Regex.Replace(m.title, "<[^>]*>", ""));
            }
        return o;
    }

    // Juno's choice is on the screen, or the camera's multiball runs (part of its hurry-up, so it has no door)
    public static string Coming() {
        foreach (var m in Modes.modes.Values) {
            if (m == null || !m.active) continue;
            if (m is JunoModeSelection) return "JunoModeSelection";
            var c = m as CameraInlaneHurryup;
            if (c != null && c.phase == CameraInlaneHurryup.PHASE.MULTIBALL) return "CameraInlaneHurryup";
        }
        return null;
    }

    public static void Lights() { Machine.CallEvent(Messages.Event.update_lights, -1, "", "pad"); }
}

}
