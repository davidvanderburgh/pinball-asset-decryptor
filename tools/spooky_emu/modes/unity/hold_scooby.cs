// hold_scooby.cs - PAD-2487: where Scooby-Doo starts its own modes, for PadHold.cs.
using System;
using System.Collections;
using System.Collections.Generic;
using System.Linq;

namespace PadModes {

public static class GameDoors {
    static readonly Door Places = new Door("the Mystery Machine's scoop", new[] { "CHASING CHARLIE", "MINER", "CREEPER",
        "SPACE KOOK", "ZOMBIE", "CUTLER", "BLACK KNIGHT", "WOULD HAVE GOTTEN AWAY", "WHERE ARE YOU" });
    static readonly Door Gang = new Door("the gang's scoop", new[] { "VELMA", "FRED", "SHAGGY", "SCOOBY", "DAPHNE",
        "GANGS ALL HERE" });
    static readonly Door Orbit = new Door("the orbit", new[] { "MYSTERY AWARD", "TOPPER VIDEO", "SNOW GHOST" });
    static readonly int[] Ids = { 16, 24, 26, 27, 28, 29, 30, 31, 52, 53, 54, 55, 56, 61, 63, 65, 66, 67, 69 };
    static Detour vuk, qualified, visited, orbit;

    public static void Make() {
        var me = typeof(GameDoors);
        foreach (var d in new[] { Places, Gang, Orbit }) PadHold.Add(d);
        vuk = PadHold.Hook(typeof(Get_a_clue_mode).GetMethod("right_vuk_coroutine"), me, "RightVuk");
        qualified = PadHold.Hook(typeof(Player).GetMethod("character_mode_is_qualified"), me, "Qualified");
        visited = PadHold.Hook(typeof(Player).GetMethod("num_character_modes_visited"), me, "Visited");
        orbit = PadHold.Hook(typeof(Mystery_Award_mode).GetMethod("anything_is_active_at_orbit"), me, "AtOrbit");
        // These three start when a count of the player's reaches the count it needs, and nothing asks more than that:
        // the needed count is out of reach while ours runs.  What was made meanwhile is kept, up to the need.
        Counter("the Mystery Machine's lock", "MYSTERY MACHINE MULTIBALL", (p, n) => p.spinner_rips_to_qualify_mm_lock += n,
            p => p.spinner_rips = Math.Min(p.spinner_rips, p.spinner_rips_to_qualify_mm_lock));
        Counter("the Scooby Snacks", "SCOOBY SNACK MULTIBALL", (p, n) => p.required_snacks_for_ssmb += n,
            p => p.collected_snacks_for_ssmb = Math.Min(p.collected_snacks_for_ssmb, p.required_snacks_for_ssmb));
        Counter("Cutler's targets", "CUTLER MULTIBALL,REDBEARD HENCHMEN", (p, n) => p.hits_to_battle_cutler += n, p => {
            for (int i = 0; i < p.cutler_hits.Length; i++) p.cutler_hits[i] = Math.Min(p.cutler_hits[i], p.hits_to_battle_cutler);
        });
    }

    const int Far = 1000;

    // a co-op game (game_type 1) has the counts of every player the same
    static void Counter(string name, string names, Action<Player, int> need, Action<Player> trim) {
        var raised = new List<Player>();
        PadHold.Add(new Door(name, names.Split(','), () => {
            var g = Mode.machine.game;
            var now = g.game_type == 1 ? g.players.ToList() : new List<Player> { Mode.player() };
            foreach (var p in now)
                if (p != null && !raised.Contains(p)) { need(p, Far); raised.Add(p); }
        }, playing => {
            foreach (var p in raised) { need(p, -Far); trim(p); }
            raised.Clear();
        }));
    }

    static IEnumerator RightVuk(Get_a_clue_mode m, bool wait) {
        if (PadHold.Held(Places)) return Eject(m);
        IEnumerator o = null;
        vuk.Call(() => o = m.right_vuk_coroutine(wait));
        return o;
    }

    // what the game does at the end of a visit with nothing to start: the ball out, the scoop ready for the next
    static IEnumerator Eject(Get_a_clue_mode m) {
        yield return null;
        Mode.machine.append_message(40, 44, 10, 1);
        m.right_vuk_coroutine_ptr = null;
    }

    static bool Qualified(Player p, int character) {
        if (PadHold.Held(Gang)) return false;
        bool o = false;
        qualified.Call(() => o = p.character_mode_is_qualified(character));
        return o;
    }

    // five of five visited starts Gang's All Here
    static int Visited(Player p) {
        int o = 0;
        visited.Call(() => o = p.num_character_modes_visited());
        return o > 4 && PadHold.Held(Gang) ? 4 : o;
    }

    static bool AtOrbit(Mystery_Award_mode m) {
        if (PadHold.Held(Orbit)) return m.EB_is_active_at_orbit();       // the extra ball is not a mode
        bool o = false;
        orbit.Call(() => o = m.anything_is_active_at_orbit());
        return o;
    }

    public static List<string> Running() {
        var o = new List<string>();
        foreach (int i in Ids) {
            Mode m;
            if (Modes.modes.TryGetValue(i, out m) && m != null && m.active) o.Add(m.name);
        }
        if (((Mystery_machine_multiball_mode)Modes.modes[47]).multiball_in_progress) o.Add("MYSTERY MACHINE MULTIBALL");
        if (((Scooby_snack_multiball_mode)Modes.modes[48]).multiball_is_running) o.Add("SCOOBY SNACK MULTIBALL");
        return o;
    }

    public static string Coming() { return null; }
    public static void Lights() { 
        foreach (var m in Modes.modes.Values)
            if (m is Get_a_clue_mode || m is Mystery_Award_mode || m is Multipurpose_leds_mode) m.update_lights();
    }
}

}
