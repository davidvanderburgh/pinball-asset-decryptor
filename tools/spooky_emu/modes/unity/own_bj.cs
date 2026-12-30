// PAD-2747: how the Practice menu starts the game's own modes, and how it sees them run.  The ids are practice_games.py's.
// Nothing here is called unless title.cfg lists practice_game lines (Practice on) and one was picked.
using System;

namespace PadModes {

public static class OwnModes {
    static int Id(string id) { return int.Parse(id.Substring(4)); }          // mode35
    static Mode Of(string id) { return Modes.modes[Id(id)]; }
    public static bool Has(string id) { return Modes.modes.ContainsKey(Id(id)); }
    public static bool Running(string id) { return Of(id).active; }

    // once the practice ball drains: a mode of the game's that saves every ball would never end
    public static void SaveOff() { if (Glue.BallSaveLeft() > 0) Glue.BallSaveSet(0); }

    public static void Start(string id) {
        int n = Id(id);
        if (n >= 58 && n <= 64) {                        // Juno's cases are worth what her menu put on them
            var j = Modes.Get<JunoModeSelection>().juno_mode_jackpot_player_value;
            if (j.PlayerValue <= 0) j.PlayerValue = 1000000;
        }
        if (n >= 35 && n <= 43) {                        // as the mode start scoop: the model town they draw on comes up
            Game.ModelCanvas.SetActive(true);            // (GRAVE DIG crashes the game without it)
            Game.WaitingRoomCanvas.SetActive(false);
        }
        Machine.append_message(0, 0, Messages.Event.start_mode, n, "pad");
    }
}

}
