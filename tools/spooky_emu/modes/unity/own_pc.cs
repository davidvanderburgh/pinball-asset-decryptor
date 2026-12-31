// PAD-2747: how the Practice menu starts the game's own modes, and how it sees them run.  The ids are practice_games.py's.
// Nothing here is called unless title.cfg lists practice_game lines (Practice on) and one was picked.
using System;
using System.Linq;
using System.Reflection;

namespace PadModes {

public static class OwnModes {
#if TCM
    static string Class(string id) {
        switch (id) {
            case "gasStation": return "gasStationMode";
            case "gasChase": return "gasChaseMode";
            case "grandpa": return "grandpaMode";
            case "subB_hitch": return "hitchhikerMode";
            case "subC_woods": return "woodsChaseMode";
            default: return id.Substring(id.IndexOf('_') + 1) + "Mode";      // subA_grave: graveMode
        }
    }
    public static bool Has(string id) { return true; }
    public static bool Running(string id) {
        if (id == "subJ_dummydoor") return Glue.G.doorMode.doorModeStarted;      // its class also runs the door itself, always
        return GameDoors.Running().Any(n => string.Equals(n, Class(id), StringComparison.OrdinalIgnoreCase));
    }

    // once the practice ball drains: a mode of the game's that saves every ball would never end
    public static void SaveOff() {
        var b = Glue.G.ballsavemode;
        if (b.standardSaveActive) b.disable_save();
        if (b.multiballSaveActive) b.disable_multiball_save();
    }

    public static void Start(string id) {
        var g = Glue.G;
        if (id == "gasStation") { g.add_mode(new gasStationMode(g)); return; }
        if (id == "gasChase") { g.add_mode(new gasChaseMode(g)); return; }
        if (id == "grandpa") { g.add_mode(new grandpaMode(g)); return; }
        if (id == "subJ_dummydoor") {
            // in a game the door's magnet has to catch the ball first; here the ball is elsewhere, so it begins as if the
            // first hit had freed that ball: with its multiball
            g.doorMode.startDummyDoorPhase1();
            g.doorMode.startDoorPhase2(true);
            return;
        }
        var list = g.doorMode.doorModeList[g.getCurrentPlayerIndex()];
        list.Remove(id);                                 // first in the door's list, wherever it was
        g.doorMode.addModeStart(id);
        g.doorMode.doorModeStartEnable = true;
        g.doorMode.doorModeStartBegin();
    }
#else
    const BindingFlags All = BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic;
    static bool On(params string[] types) { return Glue.G._modes.Any(m => m != null && types.Contains(m.GetType().Name)); }

    // Halloween's and Ultraman's programs name these two differently, and one source builds for both
    static void Add(string field, string type, int priority) {
        var g = Glue.G;
        var t = typeof(pinballController).Assembly.GetType(type);
        var m = (Mode)Activator.CreateInstance(t, new object[] { g });
        var f = g.GetType().GetField(field, All);
        if (f != null) f.SetValue(g, m);
        g.AddMode(m, priority);
    }

    public static bool Has(string id) { return true; }
    public static bool Running(string id) {
        var g = Glue.G;
        switch (id) {
            case "stalker": return g.stalkermode.modeStarted;
            case "firstkill": return On("firstkillMode", "Neronga");
            case "house": return g.housemode.mb_started;
            case "hedge": return g.hedgemode.hedge_mb_started;
            case "sanitarium": return g.middleplayfieldmode.IsMultiballStarted();
            case "tombstone": return g.captureball.IsCaptureMultiballRunning;
            case "pumpkin": return g.pumpkinMultiball.modeStarted || g.pumpkinMultiball.about_to_start;
            case "wizard": return On("wizardMode");
            case "thenight": return On("TheNight", "UltraBrothers");
            default: return g.incidentalmode.incidental_running;
        }
    }

    // once the practice ball drains: a mode of the game's that saves every ball would never end
    public static void SaveOff() {
        var b = Glue.G.ballsavemode;
        if (b.save_enabled) b.disable_save();
        if (b.mb_save_enabled) b.disable_mb_save();
    }

    public static void Start(string id) {
        var g = Glue.G;
        switch (id) {
            case "stalker": g.stalkermode.run_stalker_mode(); break;
            case "firstkill":
                if (typeof(pinballController).Assembly.GetType("Neronga") != null) Add("neronga", "Neronga", 24);
                else Add("firstkillmode", "firstkillMode", 28);
                break;
            case "house": {
                g.housemode.startMode();                  // then Halloween's multiball is a call of its own
                var mb = g.housemode.GetType().GetMethod("StartMultiball", All);
                if (mb != null) { mb.Invoke(g.housemode, null); break; }
                var hp = g.housemode.GetType().GetField("mike_health", All);         // Ultraman's: Jirah is beaten and
                hp.SetValue(g.housemode, Convert.ChangeType(0, hp.FieldType));       // the ball goes over the crossover
                g.housemode.GetType().GetMethod("sw_crossover_active", All).Invoke(g.housemode, null);
                break;
            }
            case "hedge":
                g.hedgemode.StartMultiball();
                g.ballsavemode.enable_mb_save(2, 30.0);
                g.ballsavemode.TriggerBallLaunch();
                break;
            case "sanitarium":
                g.middleplayfieldmode.start_sanitarium_mb(false);
                g.ballsavemode.enable_mb_save(1, 30);
                g.ballsavemode.TriggerBallLaunch();
                break;
            case "tombstone": g.captureball.start_capture_mb(); g.trough.launch_ball(); break;
            case "pumpkin":
                foreach (var n in new[] { "annie_combo_visited", "bj_bob_visited", "group_roam_visited" }) g.setPlayerState(n, true);
                g.pumpkinMultiball.start_mode();
                break;
            case "wizard": g.AddMode(g.wizardmode = new wizardMode(g), 28); break;
            case "thenight":
                Add("theNightUltraBros", typeof(pinballController).Assembly.GetType("TheNight") != null ? "TheNight" : "UltraBrothers", 28);
                break;
            default:                                      // incidental0 .. incidental5
                g.incidentalselect.selected_mode = int.Parse(id.Substring(10));
                g.incidentalselect.start_the_mode();
                break;
        }
    }
#endif
}

}
