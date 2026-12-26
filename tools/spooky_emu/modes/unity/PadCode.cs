// PadCode.cs - PAD-2495: a mode's own code on Spooky's Unity titles (Scooby-Doo, Beetlejuice, Halloween,
// Ultraman, Texas Chainsaw Massacre, Evil Dead), the C# twin of modes/proc/padcode_proc.py.
//
// "code = <name>" in a .mode file names <name>.cs beside it (tools/jjp_emu/MODES.md, "A mode's own code on the
// other makers").  Check and Build make <name>.dll of it (codemodes.py, with mcs against this very PadModes.dll);
// the game loads the .dll.  The code is one class based on ModeCode; it writes the functions it needs and leaves the
// rest out.  Nothing here or in what a mode's code sees is Unity's or the game's: one .cs plays on all six titles.
//
// A code mode rides on an empty blocks program, so its lamps, words, sounds and flippers are the blocks player's
// (PadBlocks.cs) and go back to the game the same way.
using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Threading;

namespace PadModes {

// What a mode's code is a class of.  Every function is optional.
public abstract class ModeCode {
    // the game's own modes this one may take the place of: set it in the class's constructor
    public string[] place_of = new string[0];
    public virtual void start(ModeApi m) { }                         // it has just started
    public virtual bool shot(ModeApi m, string sw) { return false; } // any switch hit while it runs; true: the form does not score it
    public virtual void scored(ModeApi m, string sw) { }             // the form scored one of its shots
    public virtual void tick(ModeApi m) { }                          // ten times a second while it runs
    public virtual void end(ModeApi m, string why) { }               // it is over
    public virtual void idle(ModeApi m, string sw) { }               // any switch hit in a game while it does NOT run
    public virtual void always(ModeApi m) { }                        // ten times a second while a ball is in play
    public virtual void ball(ModeApi m, string what) { }             // "game", "start", "drain", "end"
    public virtual void game_mode(ModeApi m, string name, bool started) { }    // one of the game's own modes started or ended
    public virtual void place(ModeApi m, string name) { }            // in the place of the game's own mode
}

// The code went round and round.
class CodeStalled : Exception { public CodeStalled() : base("it did not return") { } }

// The watch over the one function of a mode's code that runs (they all run on the game's own thread).  After StallS
// seconds that thread is aborted - only while the mode's own lines run, never inside a call of ModeApi, so nothing of
// the game is left half done.  A call of ModeApi past its time throws instead.
static class CodeWatch {
    public const double StallS = 2.0;
    const int StepMs = 50;
    static readonly object gate = new object();
    static Thread watch, runs;
    static int depth, inside, steps;
    static bool aborted;

    public static int Enter() {
        lock (gate) {
            if (watch == null) {
                watch = new Thread(Loop) { IsBackground = true, Name = "pad mode code" };
                watch.Start();
            }
            int was = inside;
            inside = 0;
            if (depth++ == 0) { steps = 0; aborted = false; runs = Thread.CurrentThread; }
            return was;
        }
    }

    // -> whether an abort is on its way to this thread
    public static bool Leave(int was) {
        lock (gate) { depth--; inside = was; return aborted; }
    }

    public static void Caught() { lock (gate) { aborted = false; steps = 0; } }
    public static int Depth { get { lock (gate) return depth; } }
    public static void Back(int d, int was) { lock (gate) { depth = d; inside = was; } }

    public static void In() {
        bool late;
        lock (gate) { late = depth > 0 && (aborted || steps * StepMs >= StallS * 1000); if (!late) inside++; }
        if (late) throw new CodeStalled();
    }

    public static void Out() { lock (gate) { if (inside > 0) inside--; } }

    // Steps of its own, not the clock: a game stopped and let go on (the emulator's pause) is not a stall.
    static void Loop() {
        while (true) {
            Thread.Sleep(StepMs);
            lock (gate) {
                if (depth == 0 || aborted) continue;
                steps++;
                if (steps * StepMs < StallS * 1000 || inside > 0) continue;
                aborted = true;
                try { runs.Abort(); } catch (Exception) { }
            }
        }
    }
}

// One mode's code: its class, called over the blocks player.
public class CodeRun {
    public const int MaxFaults = 5;
    public static readonly string[] Calls = { "start", "shot", "scored", "tick", "end", "idle", "always", "ball", "game_mode", "place" };
    public readonly string File, Dir;
    public readonly List<string> Has = new List<string>();
    public string Off;                       // why it is switched off
    public double NextTick, NextAlways;
    readonly string name;
    readonly Action<string> log;
    readonly ModeCode code;
    ModeApi api;
    int faults;

    static CodeRun() {
        // the code's .dll names this assembly, which no folder the game searches holds
        AppDomain.CurrentDomain.AssemblyResolve += (o, a) =>
            new AssemblyName(a.Name).Name == "PadModes" ? typeof(CodeRun).Assembly : null;
    }

    // Loads the .dll at path; what is wrong with it is thrown.
    public CodeRun(string path, string mode, Action<string> log) {
        name = mode; this.log = log;
        File = Path.GetFileNameWithoutExtension(path) + ".cs";
        Dir = Path.GetDirectoryName(path);
        if (!System.IO.File.Exists(path)) throw new Exception("there is no " + Path.GetFileName(path) + " beside the mode (Check builds it)");
        Type t;
        try { t = Assembly.LoadFrom(path).GetTypes().FirstOrDefault(x => !x.IsAbstract && typeof(ModeCode).IsAssignableFrom(x)); }
        catch (ReflectionTypeLoadException e) {
            throw new Exception(e.LoaderExceptions.Length > 0 && e.LoaderExceptions[0] != null ? e.LoaderExceptions[0].Message : e.Message);
        }
        if (t == null) throw new Exception("no class in it is based on ModeCode");
        object made = null;
        Exception bad;
        if (!Guarded(() => made = Activator.CreateInstance(t, true), out bad)) throw new Exception("its constructor did not return");
        if (bad != null) throw new Exception("its constructor failed: " + Say(bad));
        code = (ModeCode)made;
        foreach (var c in Calls) if (t.GetMethod(c).DeclaringType != typeof(ModeCode)) Has.Add(c);
    }

    // The empty program its lamps, words and sounds are kept in, with a script for each game mode it takes the place of.
    public BProgram Program() {
        var b = new BProgram("", name) { Code = this };
        if (Has.Contains("place"))
            foreach (var n in code.place_of ?? new string[0]) {
                b.Names["bgm"].Add(n);
                b.Scripts.Add(new BScript { Hat = new BHat { W = "place", I = new[] { b.Names["bgm"].Count - 1 } },
                                            Body = new List<BStmt> { new BStmt { W = "code", T = n } } });
            }
        return b;
    }

    public void Attach(BPlayer p, IBMode m) { api = new ModeApi(p, m, this); }

    public void Started(double now) { if (api != null) api.t0 = now; NextTick = now + 0.1; }

    static string Say(Exception e) {
        if (e is TargetInvocationException && e.InnerException != null) e = e.InnerException;
        string at = "";
        foreach (var ln in (e.StackTrace ?? "").Split('\n'))
            if (ln.Trim().Length > 0 && !ln.TrimStart().StartsWith("at PadModes.", StringComparison.Ordinal)) { at = ln.Trim(); break; }
        int cut = at.IndexOf(" [0x", StringComparison.Ordinal);
        if (at.IndexOf(".cs:", StringComparison.Ordinal) < 0 && cut > 0) at = at.Substring(0, cut);
        return e.GetType().Name + ": " + e.Message + (at.Length > 0 ? " (" + at + ")" : "");
    }

    // -> false: it was stopped, it did not return
    static bool Guarded(Action fn, out Exception bad) {
        bad = null;
        int d = CodeWatch.Depth, was = CodeWatch.Enter();
        try {
            bool stalled = false;
            try { fn(); }
            catch (ThreadAbortException) { throw; }
            catch (CodeStalled) { stalled = true; }
            catch (Exception e) { bad = e; }
            // an abort asked for as it returned lands here, not in the game
            if (CodeWatch.Leave(was)) for (int i = 0; i < 100; i++) Thread.Sleep(10);
            if (stalled) CodeWatch.Caught();
            return !stalled;
        } catch (ThreadAbortException) {
            Thread.ResetAbort();
            CodeWatch.Back(d, was);
            CodeWatch.Caught();
            bad = null;
            return false;
        }
    }

    // One of its functions; -> what shot() returned.
    bool Call(string what, Func<bool> fn) {
        if (Off != null || api == null || !Has.Contains(what)) return false;
        bool got = false;
        Exception bad;
        if (!Guarded(() => got = fn(), out bad)) {
            SwitchOff(what + "() did not return after " + CodeWatch.StallS.ToString(CultureInfo.InvariantCulture) + " s");
            return false;
        }
        if (bad == null) return got;
        log(name + ": " + File + ": " + what + "() failed: " + Say(bad));
        if (++faults >= MaxFaults) SwitchOff("it failed " + faults + " times");
        return false;
    }

    void SwitchOff(string why) {
        Off = why;
        log(name + ": its code " + File + " is switched off until the next power-up: " + why + ". The mode goes on by its form");
    }

    public void Start() { Call("start", () => { code.start(api); return false; }); }
    public bool Shot(string sw) { return Call("shot", () => code.shot(api, sw)); }
    public void Scored(string sw) { Call("scored", () => { code.scored(api, sw); return false; }); }
    public void Tick() { Call("tick", () => { code.tick(api); return false; }); }
    public void End(string why) { Call("end", () => { code.end(api, why); return false; }); }
    public void Idle(string sw) { Call("idle", () => { code.idle(api, sw); return false; }); }
    public void Always() { Call("always", () => { code.always(api); return false; }); }
    public void Ball(string what) { Call("ball", () => { code.ball(api, what); return false; }); }
    public void GameMode(string n, bool started) { Call("game_mode", () => { code.game_mode(api, n, started); return false; }); }
    public void PlaceOf(string n) { Call("place", () => { code.place(api, n); return false; }); }
}

// What a mode's code is handed as m.  Every name is the game's own, as in the form.
public class ModeApi {
    static readonly string[] Effects = { "dark", "fill", "chase", "wave", "rise", "drain", "breathe" };
    readonly BPlayer p;
    readonly IBMode md;
    readonly CodeRun c;
    internal double t0;

    internal ModeApi(BPlayer player, IBMode mode, CodeRun code) { p = player; md = mode; c = code; }

    int At(string kind, string name) {
        var names = md.Blocks.Names[kind];
        int i = names.IndexOf(name ?? "");
        if (i < 0) { names.Add(name ?? ""); i = names.Count - 1; }
        return i;
    }

    int FileAt(string name) {
        if (!System.IO.File.Exists(Path.Combine(c.Dir, name ?? ""))) {
            p.Host.Log(md.BName + ": " + c.File + ": no file " + name + " beside the mode");
            return -1;
        }
        var files = md.Blocks.Files;
        if (!files.Contains(name)) files.Add(name);
        return files.IndexOf(name);
    }

    static BVal Num(long n) { return new BVal { W = "n", N = n }; }

    void Do(BStmt s) {
        CodeWatch.In();
        try { p.Stmt(md, s); } finally { CodeWatch.Out(); }
    }
    void Do(string w, params long[] i) { Do(new BStmt { W = w, I = i }); }
    void DoV(string w, long v) { Do(new BStmt { W = w, V = Num(v) }); }
    void DoT(string w, string t, params long[] i) { Do(new BStmt { W = w, T = t ?? "", V = Num(0), I = i }); }
    T Ask<T>(Func<T> f) {
        CodeWatch.In();
        try { return f(); } finally { CodeWatch.Out(); }
    }

    // -- points and time
    /// Points through the game's own scoring; they add to the mode's total.
    public void score(long points) { DoV("score", points); }
    /// The mode's total of this run.
    public long total() { return Ask(() => md.BTotal); }
    /// The form's scoring shots made this run.
    public long hits() { return Ask(() => md.BMade); }
    /// One switch's hits this run.
    public long hits(string sw) { return Ask(() => p.Val(md, new BVal { W = "h", N = At("bsw", sw) })); }
    public int seconds_left() { return (int)Ask(() => p.Val(md, new BVal { W = "sl" })); }
    /// The clock to this, 1 or more.
    public void set_seconds(int seconds) { DoV("sett", Math.Max(1, seconds)); }
    /// More time (less with a minus, never under 1).
    public void add_seconds(int seconds) {
        DoV("addt", seconds < 0 ? Math.Min(0, Math.Max(seconds, 1 - seconds_left())) : seconds);
    }
    /// Milliseconds since it started.
    public long ms() { return Ask(() => (long)((p.Host.Now() - t0) * 1000)); }
    /// A clock in milliseconds that runs all the time.
    public long now() { return Ask(() => (long)(p.Host.Now() * 1000)); }

    // -- the mode
    /// a divided by b, whole; 0 when b is 0.
    public long div(long a, long b) { return b == 0 ? 0 : b == -1 ? unchecked(-a) : a / b; }
    /// What is left over of a divided by b; 0 when b is 0.
    public long mod(long a, long b) { return b == 0 || b == -1 ? 0 : a % b; }
    /// From idle(), always() or place(): start it, if a start rule could.
    public void start() { Do("startm"); }
    public void end() { Do("endm"); }
    public bool running() { return Ask(() => md.BRunning); }
    public bool can_start() { return Ask(() => p.Cond(md, new BCond { W = "can" })); }
    /// Another of your modes, by its file's name without .mode.
    public void start_mode(string mode) { DoT("startn", mode); }
    public void end_mode(string mode) { DoT("endn", mode); }
    /// From place(): the game's own mode runs after all.
    public void place_pass() { Do("pass"); }
    /// One of its rows in the operator menu: its number, or the choice's place (0 is the first).
    public long setting(string key) { return Ask(() => p.Host.Setting(md, key ?? "")); }

    // -- the screen
    public void title(string text) { DoT("title", text); }
    /// Big words on the mode's screen; "" takes them away.
    public void words(string text, int rgb = 0xffffff) { DoT("words", text, rgb); }
    /// The line under the title; "" takes it away.
    public void hud(string text) { DoT("hud", text); }
    /// An award's words, for ms milliseconds.
    public void award(string text, string sub = "", int ms = 2000) {
        Do(new BStmt { W = "award", T = text ?? "", V = Num(0), T2 = sub ?? "", I = new long[] { ms } });
    }
    /// This number in place of the mode's total, until it ends.
    public void progress(long value) { DoV("prog", value); }

    // -- the game's things
    /// One of the game's sounds.
    public void sound(string name) { Do("gsnd", At("bsnd", name)); }
    /// A sound file beside the mode.
    public void file_sound(string name) { int k = FileAt(name); if (k >= 0) Do("snd", k); }
    /// A music file beside the mode from now on; "" is the form's music again.
    public void music(string name = "") {
        int k = string.IsNullOrEmpty(name) ? -1 : FileAt(name);
        if (k >= 0 || string.IsNullOrEmpty(name)) Do("music", k);
    }
    /// A lamp in a colour (0xRRGGBB), flashing this many times a second (0: steady).
    public bool lamp(string name, int rgb, int flashes = 0) {
        if (!Ask(() => p.Host.HasLamp(name ?? ""))) {
            p.Host.Log(md.BName + ": " + c.File + ": no lamp " + name + " on this game");
            return false;
        }
        Do("lamp", At("blamp", name), rgb, flashes);
        return true;
    }
    /// From the colour it shows now to rgb over ms milliseconds.
    public void lamp_fade(string name, int rgb, int ms) { Do("fade", At("blamp", name), rgb, ms); }
    /// The lamp is the game's again.
    public void lamp_off(string name) { Do("lampoff", At("blamp", name)); }
    /// An effect over a list of lamps, first to last: show 0-7, effect "dark", "fill", "chase", "wave", "rise", "drain"
    /// or "breathe".  No names (null): that show is off.
    public void lights(int show, string[] names = null, string effect = "chase", int rgb = 0xffffff, int rgb2 = 0, int ms = 1000, int size = 1) {
        if (names == null || names.Length == 0) { Do("showoff", show); return; }
        int fx = Array.IndexOf(Effects, effect);
        if (fx < 0) throw new ArgumentException("m.lights: the effect is one of " + string.Join(", ", Effects) + ", not " + effect);
        Do(new BStmt { W = "show", I = new long[] { show, fx, rgb, rgb2, ms, size }, Ids = names.Select(n => At("blamp", n)).ToList() });
    }
    /// One of the game's own light shows, once.
    public void game_show(string name) { Do("gshow", At("bgshow", name)); }
    /// Pulse a coil (0: its own pulse), or hold it for ms.
    public void coil(string name, int ms = 0) { Do("coil", At("bcoil", name), ms); }
    public void multiball(int balls, int ball_save = 0) { Do("mb", balls, ball_save); }
    public void ball_save(int seconds) { Do("save", seconds); }
    /// true: no ball moves until you say false or the mode ends.
    public void hold_ball(bool on) { Do("hold", on ? 1 : 0); }
    /// false: the flippers are dead. The mode's end puts them back.
    public void flippers(bool on) { Do("flip", on ? 1 : 0); }
    /// The balls in play.
    public int balls() { return Ask(() => p.Host.Balls()); }
    /// false: the game's own sounds are silent. The mode's end puts them back.
    public void game_sounds(bool on) { Do("hear", on ? 1 : 0); }
    /// How much of the music is left under a callout, 0 to 100.
    public void music_duck(int keep) { Do("duck", keep); }

    // -- the game
    /// The player up, 1 to 4 (0: no game).
    public int player() { return Ask(() => p.Up()); }
    /// Whether the player up has played that mode of the game's, this game.
    public bool played(string name) { return Ask(() => p.Cond(md, new BCond { W = "pl", N = At("bgm", name) })); }
    /// A saved number: a player's (1 to 4) or everyone's (0).
    public long saved_get(string key, int player = 0, long otherwise = 0) {
        return Ask(() => p.Store == null ? otherwise : p.Store.Get(key, player, otherwise));
    }
    /// Save a number over games and power cycles.
    public void saved_put(string key, long value, int player = 0) {
        Ask(() => { if (p.Store != null) p.Store.Put(key, player, value); return 0; });
    }
    /// A line in the log, with the mode's name.
    public void log(string text) { DoT("log", text); }
}

}
