// PadHold.cs - PAD-2487: the game's own modes and multiballs held off while one of ours runs (the Unity Spooky games).
// proc/padhold_proc.py and godot/pad_hold.gd are the same thing for the other makers' games; game_holds.py has the
// lists (title.cfg: held_game, held_modes, held_multiballs).  Each game's starts are in its own hold_<game>.cs: a Door
// is one place the game starts something from, kept shut the way the game itself shuts it (its own "may this start"
// answers no, or its own pause), so no ball is caught for a mode that does not come and nothing earned is used up.
// A mode's lines: game_modes = hold | end | ignore, hold_multiballs = yes | no, allow_game_modes = <names>.
using System;
using System.Collections.Generic;
using System.Linq;
using System.Reflection;

namespace PadModes {

public sealed class Door {
    public readonly string Name;
    public readonly string[] Names;      // the game modes it starts, as game_holds.py names them
    public readonly Action Shut;         // null: a Detour asks Held each time
    public readonly Action<bool> Open;   // true: a ball is still in play
    internal bool IsShut;

    public Door(string name, string[] names, Action shut = null, Action<bool> open = null) {
        Name = name; Names = names; Shut = shut; Open = open;
    }
}

public static class PadHold {
    static PadRuntime rt;
    static readonly Dictionary<string, string> spelled = new Dictionary<string, string>();   // key -> the game's name
    static readonly HashSet<string> mbs = new HashSet<string>();
    static readonly List<Door> doors = new List<Door>();
    static readonly List<Detour> detours = new List<Detour>();
    static bool on, held;
    static float lookedAt;

    static List<string> Names(string v) {
        return (v ?? "").Split(',').Select(x => x.Trim()).Where(x => x.Length > 0).ToList();
    }

    // allow_game_modes: commas between names with spaces in them, else spaces do too (game_holds.split)
    static List<string> Allowed(string v) {
        bool spaces = spelled.Values.Any(x => x.Contains(" "));
        return (spaces ? Names(v) : (v ?? "").Split(new[] { ',', ' ' }, StringSplitOptions.RemoveEmptyEntries).ToList())
            .Select(PadRuntime.PlaceKey).ToList();
    }

    public static void Load(PadRuntime r, Dictionary<string, string> title) {
        rt = r;
        foreach (var n in Names(PadRuntime.Get(title, "held_modes", ""))) spelled[PadRuntime.PlaceKey(n)] = n;
        foreach (var n in Names(PadRuntime.Get(title, "held_multiballs", ""))) {
            spelled[PadRuntime.PlaceKey(n)] = n;
            mbs.Add(PadRuntime.PlaceKey(n));
        }
        on = spelled.Count > 0;
        foreach (var m in r.All) {
            string p = m.Get("game_modes", "hold").Trim().ToLowerInvariant();
            if (p != "hold" && p != "end" && p != "ignore") {
                Loader.Log(m.Name + ": game_modes = " + p + ": not hold, end or ignore; hold");
                p = "hold";
            }
            m.GameModes = on ? p : "ignore";
            string mb = m.Get("hold_multiballs", "yes").Trim().ToLowerInvariant();
            m.HoldMultiballs = !(mb == "no" || mb == "off" || mb == "0" || mb == "false");
            m.AllowModes = new HashSet<string>(Allowed(m.Get("allow_game_modes", "")));
        }
        if (!on) return;
        if (r.All.Any(m => m.GameModes == "hold")) GameDoors.Make();
        Loader.Log("the game's own modes: " + spelled.Count + " name(s), " + doors.Count + " door(s)");
    }

    public static Door Add(Door d) { doors.Add(d); return d; }

    // a method of the game's answered by ours; the size: Mono puts a very small method straight into its callers
    public static Detour Hook(MethodBase game, Type ours, string name) {
        if (game == null) throw new Exception("no method of the game's for " + name);
        var d = new Detour(game, ours.GetMethod(name, BindingFlags.Static | BindingFlags.NonPublic | BindingFlags.Public));
        detours.Add(d);
        var body = game.GetMethodBody();
        Loader.Log("the game's own modes: " + d.Name + " asks ours first (" + (body == null ? 0 : body.GetILAsByteArray().Length) + " bytes)");
        return d;
    }

    static bool Minds(CMode m, string k) {
        return spelled.ContainsKey(k) && !m.AllowModes.Contains(k) && (m.HoldMultiballs || !mbs.Contains(k));
    }

    static HashSet<string> Running() { return new HashSet<string>(GameDoors.Running().Select(PadRuntime.PlaceKey)); }

    // the game's mode m waits for (or ends for), or null
    public static string Busy(CMode m) {
        if (!on || m.GameModes == "ignore") return null;
        foreach (var k in Running()) if (Minds(m, k)) return spelled[k];
        return null;
    }

    // what keeps m from starting: a mode that runs, or one about to that ours could not stop any more
    public static string Waits(CMode m) {
        string b = Busy(m);
        if (b != null || !on || m.GameModes == "ignore") return b;
        string w = GameDoors.Coming();
        if (w == null) return null;
        string k = PadRuntime.PlaceKey(w);
        return !spelled.ContainsKey(k) || Minds(m, k) ? w : null;
    }

    public static bool Multiball() { return on && Running().Any(mbs.Contains); }

    // a mode of ours starts in its place (in_place_of, or a place script): the game's start goes on, and is caught there
    static bool Taken(string k) {
        if (rt.Blocks != null && rt.Blocks.Claims(new[] { spelled[k] })) return true;
        return rt.All.Any(m => m.InPlace.Contains(k) && !m.Running && rt.Blocked(m) == null);
    }

    // the mode of ours that keeps d shut now, and the names it holds there
    static CMode Keeper(Door d, out List<string> names) {
        names = null;
        if (!on) return null;
        var keys = d.Names.Select(PadRuntime.PlaceKey).ToList();
        foreach (var m in rt.All) {
            if (!m.Running || m.GameModes != "hold" || keys.Any(m.AllowModes.Contains)) continue;
            var o = keys.Where(k => Minds(m, k)).ToList();
            if (o.Count == 0) continue;
            if (keys.Any(Taken)) return null;
            if (Running().Overlaps(keys)) return null;      // it runs already: its own rules are not ours to stop
            names = o;
            return m;
        }
        return null;
    }

    public static bool Held(Door d) {
        try {
            List<string> names;
            var m = Keeper(d, out names);
            if (m == null) return false;
            Tell(m, names);
            return true;
        } catch (Exception e) { Loader.Log("the game's own modes: " + d.Name + ": " + e.Message); return false; }
    }

    static void Tell(CMode m, List<string> names) {
        held = true;
        var fresh = names.Where(m.HeldTold.Add).Select(k => spelled[k]).ToArray();
        if (fresh.Length > 0) Loader.Log(m.Name + ": the game's " + string.Join(", ", fresh) + " held off");
    }

    // one of ours starts: the doors shut before the game sees anything more
    public static void Started(CMode m) { m.HeldTold.Clear(); Tick(true); }

    // ten times a second: the game opens its doors again by itself
    public static void Tick(bool now) {
        if (!on || rt == null) return;
        if (!now && PadTime.Now - lookedAt < 0.1f && PadTime.Now >= lookedAt) return;
        lookedAt = PadTime.Now;
        foreach (var m in rt.All.Where(x => x.Running && x.GameModes == "end").ToList()) {
            string b = Busy(m);
            if (b != null) rt.Stop(m, "the game's " + b + " runs");
        }
        bool any = false, playing = rt.Playing();
        foreach (var d in doors) {
            bool h = Held(d);
            any |= h;
            if (d.Shut == null) continue;
            try {
                if (h) { d.IsShut = true; d.Shut(); }
                else if (d.IsShut) { d.IsShut = false; d.Open(playing); }
            } catch (Exception e) { Loader.Log("the game's own modes: " + d.Name + ": " + e); }
        }
        if (held && !any) {
            held = false;
            Loader.Log("the game's own modes may start again");
            if (playing) try { GameDoors.Lights(); } catch (Exception e) { Loader.Log("the game's own modes: lights: " + e.Message); }
        }
    }
}

}
