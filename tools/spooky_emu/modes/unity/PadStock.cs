// PadStock.cs - PAD-2368: the game's own modes, changed (.stock files, tools/jjp_emu/MODES.md) on Spooky's Unity games.
//
// A .stock file names one of the game's mode classes.  points / points_x change the amount that mode hands the game's
// score call, before the game's own multipliers; shots_off keeps switches from that one mode, and the game's other modes
// still get them.  Which modes take which is read off each game's code by stockscan.py into the port (its "stock").
//
//   Beetlejuice, Scooby-Doo   the score call is the mode's own method, so "this" is the mode; its SwitchHit / process_message
//                             is skipped for a switch in shots_off
//   Evil Dead, Texas Chainsaw, Halloween, Ultraman   the score call is the game's: the mode is the first mode class among
//                             its callers; shots_off is one sw_<symbol>_active method, which then answers "go on"
using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Reflection;

namespace PadModes {

public class StockMode {
    public string File, Mode;
    public long Points;
    public double X = 1;
    public HashSet<string> Off = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
    public bool Scores { get { return Points > 0 || X != 1; } }
}

public static class PadStock {
    public const int Max = 32;
    public static readonly Dictionary<string, StockMode> By = new Dictionary<string, StockMode>();
    const BindingFlags Any = BindingFlags.Static | BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic;
    const BindingFlags Own = BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic | BindingFlags.DeclaredOnly;
    static readonly Dictionary<MethodBase, Detour> hooks = new Dictionary<MethodBase, Detour>();
    static readonly HashSet<MethodBase> running = new HashSet<MethodBase>();

    public static void Load(string dir) {
        try {
            foreach (var f in Directory.GetFiles(dir, "*.stock").OrderBy(x => x, StringComparer.Ordinal).Take(Max)) Read(f);
            if (By.Count == 0) return;
            Glue.StockHooks();
            Loader.Log(By.Count + " .stock file(s): " + string.Join(", ", By.Keys.ToArray()));
        } catch (Exception e) { Loader.Log("STOCK: FAIL - " + e); }
    }

    static void Read(string f) {
        var s = new StockMode { File = Path.GetFileName(f), Mode = "" };
        foreach (var kv in PadRuntime.Parse(File.ReadAllText(f))) {
            string v = kv.Value.Trim();
            if (kv.Key == "mode") s.Mode = v;
            else if (kv.Key == "points") long.TryParse(v.Replace(",", "").Replace("_", ""), out s.Points);
            else if (kv.Key == "points_x") {
                double x;
                if (double.TryParse(v, NumberStyles.Float, CultureInfo.InvariantCulture, out x) && x > 0) s.X = x;
            } else if (kv.Key == "shots_off")
                foreach (var w in v.Split(new[] { ' ', ',', '\t' }, StringSplitOptions.RemoveEmptyEntries)) s.Off.Add(w);
        }
        if (s.Mode.Length == 0) { Loader.Log(s.File + ": no mode = line, left out"); return; }
        if (TypeOf(s.Mode) == null) { Loader.Log(s.File + ": FAIL - this game has no mode " + s.Mode); return; }
        By[s.Mode] = s;
        Loader.Log("STOCK " + s.File + ": " + s.Mode + (s.Points > 0 ? ", points " + s.Points : "") +
            (s.X != 1 ? ", points x" + s.X.ToString(CultureInfo.InvariantCulture) : "") +
            (s.Off.Count > 0 ? ", shots off " + string.Join(" ", s.Off.ToArray()) : ""));
    }

    public static Type TypeOf(string mode) {
        return typeof(Mode).Assembly.GetTypes().FirstOrDefault(t => t.Name == mode && t.IsSubclassOf(typeof(Mode)));
    }

    public static bool AnyScores { get { return By.Values.Any(s => s.Scores); } }

    // the game's method *name* of *t* goes through Glue's *ours* first
    public static Detour Hook(Type t, string name, Type[] args, string ours) {
        var mi = t.GetMethod(name, Any, null, args, null);
        if (mi == null) throw new Exception(t.Name + "." + name + " is not in this game");
        Detour d;
        if (!hooks.TryGetValue(mi, out d))
            hooks[mi] = d = new Detour(mi, typeof(Glue).GetMethod(ours, Any));
        return d;
    }

    // The award *mode* makes with *amount*: the .stock file's own, or the game's
    public static long Award(string mode, long amount) {
        StockMode s;
        if (mode == null || amount <= 0 || !By.TryGetValue(mode, out s) || !s.Scores) return amount;
        long to = s.Points > 0 ? s.Points : (long)Math.Round(amount * s.X);
        if (to != amount) Loader.Log("STOCK " + s.Mode + ": award " + to + " (the game's " + amount + ")");
        return to;
    }

    public static int AwardInt(string mode, int amount) { return (int)Math.Min(int.MaxValue, Award(mode, amount)); }

    // The mode whose code called the game's score: the first mode class among the callers (its lambdas and coroutines
    // are classes inside it)
    public static string Caller() {
        var st = new System.Diagnostics.StackTrace(2, false);
        for (int i = 0; i < st.FrameCount && i < 24; i++) {
            var m = st.GetFrame(i).GetMethod();
            var t = m == null ? null : m.DeclaringType;
            while (t != null && t.DeclaringType != null) t = t.DeclaringType;
            if (t != null && t.IsSubclassOf(typeof(Mode)) && t != typeof(Hook)) return t.Name;
        }
        return null;
    }

    static bool Skips(string mode, string sw) {
        StockMode s;
        if (sw == null || !By.TryGetValue(mode, out s) || !s.Off.Contains(sw)) return false;
        Loader.Log("STOCK " + mode + ": " + sw + " goes by it");
        return true;
    }

    // ---- one handler for every switch (Beetlejuice, Scooby-Doo): Glue's *ours* asks Dispatch
    public static void OffByHandler(string name, Type[] args, string ours) {
        foreach (var s in By.Values.Where(x => x.Off.Count > 0)) {
            var t = TypeOf(s.Mode);
            var mi = t.GetMethod(name, Own, null, args, null);
            if (mi == null) { Loader.Log(s.File + ": FAIL - " + s.Mode + " hears no switches of its own"); continue; }
            Hook(t, name, args, ours);
        }
    }

    // *self* was handed switch *sw* (null: not a switch).  False when it goes by the mode; else the game's own code ran.
    public static bool Dispatch(object self, string name, Type[] args, string sw, Action go) {
        if (Skips(self.GetType().Name, sw)) return false;
        // a listed mode may be the base of another one: run the most derived hook not already on the way
        for (var t = self.GetType(); t != null && t != typeof(object); t = t.BaseType) {
            var mi = t.GetMethod(name, Own, null, args, null);
            Detour d;
            if (mi == null || !hooks.TryGetValue(mi, out d) || running.Contains(mi)) continue;
            running.Add(mi);
            try { d.Call(go); } finally { running.Remove(mi); }
            return true;
        }
        go();
        return true;
    }

    // ---- a method a switch (sw_<symbol>_active): the mode's own answers "go on to the next mode"
    public static bool GoesBy(object self) { Loader.Log("STOCK " + self.GetType().Name + ": a shots_off switch goes by it"); return true; }
    public static void OffByMethod() {
        foreach (var s in By.Values)
            foreach (var w in s.Off) {
                var mi = TypeOf(s.Mode).GetMethods(Own).FirstOrDefault(m => m.GetParameters().Length == 0 &&
                    string.Equals(m.Name, "sw_" + w + "_active", StringComparison.OrdinalIgnoreCase));
                if (mi == null) { Loader.Log(s.File + ": FAIL - " + s.Mode + " does not use " + w); continue; }
                new Detour(mi, typeof(PadStock).GetMethod("GoesBy"));
            }
    }
}

}
