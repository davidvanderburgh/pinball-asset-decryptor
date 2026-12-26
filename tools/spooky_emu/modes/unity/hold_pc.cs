// hold_pc.cs - PAD-2487: where Halloween and Ultraman (Pinotaur), and Texas Chainsaw Massacre (-d:TCM), start their own
// modes, for PadHold.cs.
using System;
using System.Collections.Generic;
using System.Linq;
using System.Reflection;

namespace PadModes {

public static class GameDoors {
#if TCM
    // logicMode.modeProgress is the game's own "modes may progress", and what the door and the grinder ask; the front
    // scoop has scoopSelectionPaused, the hook lock hookLockPause.  Its progressDisable() does more than that: not used.
    static readonly string[] Progress = { "graveMode", "hitchhikerMode", "woodsChaseMode", "leatherfaceMode", "cookMode",
        "familyMode", "dinnerMode", "kirkMode", "pamMode", "jerryMode", "franklinMode", "sallyMode", "doorMode",
        "gasStationMode", "gasChaseMode", "grandpaMode" };
    static readonly string[] Scoop = { "storeMode", "characterSelectMode", "mystery" };
    static readonly string[] Hook = { "hookLockMB" };
    static bool progressWas, hookWas;

    public static void Make() {
        PadHold.Add(new Door("the door and the grinder", Progress, () => {
            var l = Glue.G.logicMode;
            if (!l.modeProgress) return;            // a ball's start turns it on again
            progressWas = true;
            l.modeProgress = false;
            Glue.G.doorMode.doorModeStartCheck();
        }, playing => {
            if (progressWas && playing) {
                Glue.G.logicMode.modeProgress = true;
                Glue.G.logicMode.checkDoorAndFrenzyMode();
            }
            progressWas = false;
        }));
        PadHold.Add(new Door("the front scoop", Scoop, () => Glue.G.logicMode.scoopSelectionPaused = true,
            playing => Glue.G.logicMode.scoopSelectionPaused = false));
        PadHold.Add(new Door("the hook lock", Hook, () => {
            var h = Glue.G.hookLockMode;
            if (h.hookLockPaused) return;           // it turns the lock away: once
            hookWas = true;
            h.hookLockPause(true);
        }, playing => {
            if (hookWas) Glue.G.hookLockMode.hookLockPause(false);
            hookWas = false;
        }));
    }

    public static List<string> Running() {
        var o = Glue.G._modes.Where(m => m != null && !(m is Hook)).Select(m => m.GetType().Name)
            .Where(n => n != "doorMode").ToList();           // always there: its door frenzy counts, by its phase
        var d = Glue.G.doorMode;
        if (d != null && d.doorModeStarted && d.doorModePhase > 0) o.Add("doorMode");
        return o;
    }

    // the balls of the bonus ball mode are on their way
    public static string Coming() { return Glue.G._modes.Any(m => m != null && m.GetType().Name == "bonusBallMode") ? "bonusBallMode" : null; }
    public static void Lights() { Glue.G.logicMode.update_lamps(); }
#else
    static readonly BindingFlags All = BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic;
    static readonly Door House = new Door("the house", new[] { "houseMode", "pumpkinMultiball" });
    static readonly Door Scoop = new Door("the right scoop", new[] { "incidentalSelect", "incidentalmode", "stalkerMode",
        "firstkillMode", "Neronga", "bloodStoreMode", "drivetheevilback", "wizardMode", "TheNight", "UltraBrothers",
        "pumpkinMultiball" });
    static readonly Door Hedge = new Door("the hedges", new[] { "hedgemode" });
    static readonly Door Upper = new Door("the upper scoop", new[] { "middleplayfieldmode" });
    static readonly Door Capture = new Door("the capture ball", new[] { "captureball" });
    static readonly Door Blood = new Door("the blood", new[] { "bloodMode" });
    static Detour main, scoop, left, restart, upper, balcony, capture, blood;

    public static void Make() {
        var me = typeof(GameDoors);
        foreach (var d in new[] { House, Scoop, Hedge, Upper, Capture, Blood }) PadHold.Add(d);
        main = PadHold.Hook(typeof(modeConfig).GetMethod("ModeRunningMain", All), me, "ModeRunningMain");
        scoop = PadHold.Hook(typeof(RightScoopMode).GetMethod("MainRightScoopLogic", All), me, "MainRightScoopLogic");
        left = PadHold.Hook(typeof(hedgeMode).GetMethod("CheckLeftSubway", All), me, "CheckLeftSubway");
        restart = PadHold.Hook(typeof(hedgeMode).GetMethod("sw_rightscoop_active", All), me, "HedgeScoop");
        upper = PadHold.Hook(typeof(middlePlayfieldMode).GetMethod("CheckUpperScoop", All), me, "CheckUpperScoop");
        balcony = PadHold.Hook(typeof(middlePlayfieldMode).GetMethod("start_sanitarium_mb", All), me, "Sanitarium");
        capture = PadHold.Hook(typeof(captureBall).GetMethod("sw_lower_right_drop_opto_inactive", All), me, "CaptureLock");
        blood = PadHold.Hook(typeof(bloodMode).GetMethod("StartBlood", All), me, "StartBlood");
    }

    // "one of the main modes runs": the house's locks and the pumpkin (Pigmon) multiball wait for that by themselves
    static bool ModeRunningMain(modeConfig g, bool middle, bool house, string except) {
        if (PadHold.Held(House)) return true;
        bool o = false;
        main.Call(() => o = g.ModeRunningMain(middle, house, except));
        return o;
    }

    // everything the right scoop starts, after its extra ball: the ball goes back out
    static bool MainRightScoopLogic(RightScoopMode s) {
        if (PadHold.Held(Scoop)) { Glue.G.subwaymode.allowBothSubwaysToEject = true; return true; }
        object o = true;
        scoop.Call(() => o = ((MethodInfo)scoopMi).Invoke(s, null));
        return (bool)o;
    }
    static readonly MethodInfo scoopMi = typeof(RightScoopMode).GetMethod("MainRightScoopLogic", All);

    // the third hedge's ball in the left subway: out again, the hedges stay collected
    static void CheckLeftSubway(hedgeMode h) {
        var g = Glue.G;
        if (!h.hedge_mb_started && g.wizardmode == null && !g.stalkermode.modeStarted && h.count_hedges_collected() == 3 &&
            h.count_subway() > 0 && PadHold.Held(Hedge)) { g.subwaymode.OkToEjectLeftSubwayAndDoIt(); return; }
        left.Call(h.CheckLeftSubway);
    }

    static bool HedgeScoop(hedgeMode h) {
        if (h.waiting_for_restart && PadHold.Held(Hedge)) return true;
        bool o = true;
        restart.Call(() => o = h.sw_rightscoop_active());
        return o;
    }

    // locked_out is its own "not now": the ball is kicked back out
    static void CheckUpperScoop(middlePlayfieldMode m) {
        bool hold = PadHold.Held(Upper), was = m.locked_out;
        if (hold) m.locked_out = true;
        try { upper.Call(m.CheckUpperScoop); } finally { if (hold) m.locked_out = was; }
    }

    static void Sanitarium(middlePlayfieldMode m, bool earned) {
        if (!PadHold.Held(Upper)) balcony.Call(() => m.start_sanitarium_mb(earned));
    }

    static bool CaptureLock(captureBall c) {
        if (!c.ball_locked && PadHold.Held(Capture)) return true;
        bool o = true;
        capture.Call(() => o = c.sw_lower_right_drop_opto_inactive());
        return o;
    }

    static void StartBlood(bloodMode b, int many) {
        if (!PadHold.Held(Blood)) blood.Call(() => b.StartBlood(many));
    }

    // its modes are all in _modes from power on: what runs says so with flags of its own
    public static List<string> Running() {
        var g = Glue.G;
        var o = new List<string>();
        if (g.housemode.modeStarted || g.housemode.mb_started) o.Add("houseMode");
        if (g.hedgemode.hedge_mb_started) o.Add("hedgemode");
        if (g.ModeRunningMiddlePlayfieldInPreMode() || g.middleplayfieldmode.IsMultiballStarted()) o.Add("middleplayfieldmode");
        if (g.captureball.IsCaptureMultiballRunning) o.Add("captureball");
        if (g.pumpkinMultiball.modeStarted) o.Add("pumpkinMultiball");
        if (g.stalkermode.modeStarted) o.Add("stalkerMode");
        if (g.incidentalmode.incidental_running) o.Add("incidentalmode");
        if (g.incidentalselect.modestarted) o.Add("incidentalSelect");
        if (g.bloodstoremode.modestarted) o.Add("bloodStoreMode");
        if (g.bloodmode.modeStarted) o.Add("bloodMode");
        if (g.driveTheEvilBack.IsPopOutActive) o.Add("drivetheevilback");
        if (g.wizardmode != null) o.Add("wizardMode");
        if (g.theNightUltraBros != null) o.Add(g.theNightUltraBros.GetType().Name);
        foreach (var m in g._modes)                           // Ultraman's Neronga, Halloween's First Kill
            if (m != null && (m.GetType().Name == "Neronga" || m.GetType().Name == "firstkillMode")) o.Add(m.GetType().Name);
        return o;
    }

    // a ball held behind the tombstone is let go by a hit there, which starts its multiball: nothing can hold that off.
    // The hedges' film plays for eight seconds before their multiball runs.
    public static string Coming() {
        if (Glue.G.hedgemode.ok_to_skip) return "hedgemode";
        return Glue.G.captureball.ball_locked ? "captureball" : null;
    }
    public static void Lights() { Glue.G.update_lamps(); }
#endif
}

}
