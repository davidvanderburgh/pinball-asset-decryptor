// PAD-2747: how the Practice menu starts the game's own modes, and how it sees them run.  The ids are practice_games.py's.
// Nothing here is called unless title.cfg lists practice_game lines (Practice on) and one was picked.
using System;
using System.Linq;

namespace PadModes {

public static class OwnModes {
    // the class that runs it
    static string Class(string id) {
        switch (id) {
            case "sanity": return "sanityMode";
            case "mirror": return "mirrorMode";
            case "frenzy": return "deaditeFrenzyMode";
            case "double": return "doubleDeaditeMode";
            case "cabin": return "cabinMBMode";
            case "boomstick": return "boomstickMBmode";
            case "henrietta": return "henriettaMBmode";
            case "cheryl": return "cherlyMBmode";
            case "kitchen": return "kitchenFightMode";
            case "delta88": return "delta88mode";
            case "midnight": return "midnightMadnessMode";
            default: return id;
        }
    }
    public static bool Has(string id) { return true; }
    public static bool Running(string id) { return Glue.G.modes.Any(m => m != null && !(m is Hook) && m.modeStarted && m.GetType().Name == Class(id)); }

    // once the practice ball drains: a mode of the game's that saves every ball would never end
    public static void SaveOff() {
        var b = Glue.G.ballsavemode;
        b.infiniteNormalSave = false;
        if (b.standardSaveActive || b.multiballSaveActive) b.disable_saves();
        // Midnight Madness serves three balls on the launch button and only ends once its time is up: its time is up
        if (!Glue.G.trough.multiballLaunchAutomatic)
            foreach (var m in Glue.G.modes.OfType<midnightMadnessMode>().ToList())
                if (m.modeStarted) { Loader.Log("practice: Midnight Madness: its time is up"); m.timeOver(); }
    }

    public static void Start(string id) {
        var g = Glue.G;
        switch (id) {
            case "evilAwakens": g.add_mode(new evilAwakens(g)); break;
            case "hackedToBits": g.add_mode(new hackedToBits(g)); break;
            case "wontLetLeave": g.add_mode(new wontLetLeave(g)); break;
            case "undyingLove": g.add_mode(new undyingLove(g)); break;
            case "chasedByEvil": g.add_mode(new chasedByEvil(g)); break;
            case "helloLover": g.add_mode(new helloLover(g)); break;
            case "giveBackHand": g.add_mode(new giveBackHand(g)); break;
            case "evilAsh": g.add_mode(new evilAsh(g)); break;
            case "destroyBook": g.add_mode(new destroyBook(g)); break;
            case "heroFromSky": g.add_mode(new heroFromSky(g)); break;
            case "kandarianDemon": g.add_mode(new kandarianDemon(g)); break;
            case "hailToTheKing": g.add_mode(new hailToTheKing(g)); break;
            case "sanity": g.logic.player.nextSanityModeIs = "SANITY LAUGHING"; g.logic.startSanityLaughingMode(); break;
            case "mirror": g.logic.player.nextSanityModeIs = "MIRROR MIRROR"; g.logic.startSanityLaughingMode(); break;
            case "henrietta": g.logic.startHenriettaMode(); break;
            case "cheryl": g.logic.startCherylMBmode(); break;
            case "kitchen": g.logic.startKitchenFightMode(); break;
            case "delta88": g.logic.startDelta88Mode(); break;
            case "midnight": g.logic.startMidnightMadnessMode(false); break;
            case "cabin": g.cabin.cabinMultiballStartExternal(false); break;
            case "boomstick": g.shotgun.startBoomstickMB(); break;
            case "frenzy": g.logic.player.nextDeaditeModeIs = "FRENZY"; g.deadites.deaditeModeStart(); break;
            case "double": g.logic.player.nextDeaditeModeIs = "DOUBLE"; g.deadites.deaditeModeStart(); break;
        }
    }
}

}
