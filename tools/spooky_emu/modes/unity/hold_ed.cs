// hold_ed.cs - PAD-2487: where Evil Dead starts its own modes, for PadHold.cs.  The game holds its features off while
// one of its modes runs (logic.mode0disable, and a pause for the cabin, the shotgun and the deadites that names who
// asks): ours asks the same way.  The mode lit at the right ramp has no such pause: the ball goes back out there.
using System;
using System.Collections.Generic;
using System.Linq;
using System.Reflection;

namespace PadModes {

public static class GameDoors {
    static readonly Door Movie = new Door("the right ramp's movie modes", new[] { "Evil Awakens", "Hacked to Bits",
        "It Won't Let Us Leave", "Undying Love", "Chased By Evil", "Hello Lover", "Give Me Back My Hand", "Evil Ash" });
    static readonly Door Wizards = new Door("the right ramp's wizard modes", new[] { "Destroy the Book", "Hero from the Sky",
        "Kandarian Demon", "Hail to the King" });
    static readonly string[] Trap = { "Sanity Laughing", "Mirror Mirror", "Henrietta Multiball", "Cheryl Multiball",
        "Kitchen Fight", "Delta 88", "Video Mode", "Midnight Madness" };
    static Detour movie, wizard;
    static Mode key;

    static ed G { get { return Glue.G; } }

    public static void Make() {
        var me = typeof(GameDoors);
        PadHold.Add(Movie);
        PadHold.Add(Wizards);
        movie = PadHold.Hook(typeof(rightRamp).GetMethod("rampStartMovieMode"), me, "MovieMode");
        wizard = PadHold.Hook(typeof(rightRamp).GetMethod("rampStartWizardMode"), me, "WizardMode");
        PadHold.Add(new Door("the trapdoor and the book", Trap, () => { if (G.logic.mode0active) G.logic.mode0disable(); },
            playing => {
                if (!playing || G.logic.modesActive != 0) return;     // the next ball, or its mode's end, does it
                G.logic.mode0enable(true, true);
                G.logic.mode0enableTrapModes(true);
                G.logic.liteWizardModeAtRightRamp();
            }));
        PadHold.Add(new Door("the cabin", new[] { "Cabin Multiball" }, () => G.cabin.cabinAdvancePause(Key),
            playing => G.cabin.cabinAdvanceResume(Key)));
        PadHold.Add(new Door("the shotgun", new[] { "Boomstick Multiball" }, () => {
            var s = G.shotgun.boomstickSuppressor;
            if (s.Contains(Key)) return;
            if (s.Count > 0) s.Add(Key);            // paused already: a second pause would forget its shells
            else G.shotgun.boomstickMBdisable(Key);
        }, playing => G.shotgun.boomstickMBenable(Key, true)));
        PadHold.Add(new Door("the deadites", new[] { "Deadite Frenzy", "Double Deadites" }, () => {
            if (!G.deadites.deaditeProgressSuppressor.Contains(Key)) G.deadites.doubleDeaditeAdvancePause(Key);
        }, playing => G.deadites.doubleDeaditeAdvanceResume(Key)));
    }

    static Mode Key { get { return key ?? (key = new blankMode(G, "PADhold")); } }

    static void MovieMode(rightRamp r) {
        if (PadHold.Held(Movie)) r.ejectRamp("HELD");
        else movie.Call(r.rampStartMovieMode);
    }

    static void WizardMode(rightRamp r) {
        if (PadHold.Held(Wizards)) r.ejectRamp("HELD");
        else wizard.Call(r.rampStartWizardMode);
    }

    public static List<string> Running() {
        return G.modes.Where(m => m != null && !(m is Hook) && m.modeStarted && m.Name != null).Select(m => m.Name).ToList();
    }

    // the ball is in the basement after the shells: pausing the shotgun now would forget it and leave the room up
    public static string Coming() {
        return G.logic.player.shellState == Player.shell.boomMBfindShells ? "Boomstick Multiball" : null;
    }
    public static void Lights() { }
}

}
