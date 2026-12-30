// PAD-2747: how the Practice menu starts the game's own modes, and how it sees them run.  The ids are practice_games.py's.
// Nothing here is called unless title.cfg lists practice_game lines (Practice on) and one was picked.
using System;

namespace PadModes {

public static class OwnModes {
    static int Id(string id) { return int.Parse(id.Substring(4)); }          // case29
    static Mode Of(string id) { return Modes.modes[Id(id)]; }
    public static bool Has(string id) { return Modes.modes.ContainsKey(Id(id)); }
    public static bool Running(string id) { return Of(id).active; }

    // as the Mystery Machine's scoop starts a case: the five it runs over stop first
    // once the practice ball drains: a mode of the game's that saves every ball would never end
    public static void SaveOff() { if (Glue.BallSaveLeft() > 0) Glue.BallSaveSet(0); }

    public static void Start(string id) {
        var m = Of(id);
        foreach (int n in new[] { 21, 47, 11, 62, 64 }) Mode.machine.append_message(0, 0, 3, n);
        var p = Mode.player();
        p.case_score = 0; p.hurry_up_score = 0; p.bravery_meter_level = m.time_limit;
        int who = Id(id);
        if (who >= 52 && who <= 56) p.qualified_character_mode = (byte)who;
        if (who == 66) p.gangs_all_here_visited = true;
        Mode.machine.append_message(0, 0, 2, who);
    }
}

}
