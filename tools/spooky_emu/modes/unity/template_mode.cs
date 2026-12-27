// A mode in C#. Every function is optional; delete the ones you do not need.
// The .mode file still sets its name, time, screen and sounds, and what starts it.
// Save, then press Try it. Errors are written to the log.
using System;
using PadModes;

public class MyMode : ModeCode {
    long jackpots;

    // The mode has just started.
    public override void start(ModeApi m) {
        jackpots = 0;
        m.hud("HIT ANYTHING");
    }

    // A switch was hit while the mode runs. Return true to keep the form from scoring it.
    public override bool shot(ModeApi m, string sw) {
        jackpots += 1;
        m.score(1000 * jackpots);
        if (jackpots == 10) {
            m.award("TEN HITS", "MORE TIME");
            m.add_seconds(10);
        }
        return false;
    }

    // Ten times a second while the mode runs.
    public override void tick(ModeApi m) {
        if (m.total() >= 1000000) m.end();
    }

    // The mode is over: time ran out, the ball ended, or its own code ended it.
    public override void end(ModeApi m, string why) {
        m.log(jackpots + " hits, " + m.total() + " points (" + why + ")");
    }

    // A switch was hit in a game while the mode is not running.
    // public override void idle(ModeApi m, string sw) {
    //     if (sw == "name of a switch" && m.can_start()) m.start();
    // }
}
