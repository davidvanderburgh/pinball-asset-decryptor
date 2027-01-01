// PadBlocks.cs - modes made of blocks on Spooky's Unity titles (PAD-2039), the C# twin of
// tools/spooky_emu/modes/proc/padblocks_proc.py: the same .blk lines (spkblocks.py, PB's words),
// the same moments and the same log lines, so one proof (proof_spkblocks.py) reads both.
//
// It touches neither Unity nor the game: a mode is an IBMode (PadModes.cs's CMode) and the game is
// an IBlocksHost (PadModes.cs's BlocksHost over the Glue), so the tests build it with mcs against a
// stand-in game and play the proof's switches on mono.
using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using System.Runtime.InteropServices;
using System.Text;

namespace PadModes {

public interface IBMode {
    string BName { get; }
    string BFile { get; }
    bool BRunning { get; }
    int BSeconds { get; }               // 0: until the ball ends
    double BLeft { get; }               // seconds left (timed modes)
    void BSetLeft(double secs);         // and timed from now on
    long BMade { get; }
    long BTotal { get; set; }
    string BTitle { get; set; }
    BProgram Blocks { get; }
}

public interface IBlocksHost {
    double Now();
    // PAD-2746: m's program is b from now on; with no b -> "", or why m cannot take the place of a mode of the game's yet
    string Take(IBMode m, BProgram b);
    void Log(string s);
    bool Playing();                     // a ball in play, a player up
    bool InGame();
    bool CanStart(IBMode m);
    void Start(IBMode m, string why);
    void Stop(IBMode m, string why);
    long Award(long points);            // -> what the player's score went up by
    int Balls();                        // balls in play
    int Player();                       // 1-based
    void Multiball(IBMode m, int balls, int save);
    void BallSave(IBMode m, int secs);
    double BallSaveLeft();              // PAD-2743: seconds left of the game's own ball save, 0: none runs
    void BallSaveSet(double secs);      // that time set (0 ends it)
    void BallSaveHand();                // the ball just saved is the player's to launch
    void GameSound(IBMode m, string name);
    void FileSound(IBMode m, string name);
    void Music(IBMode m, string name);  // null: the mode's own music again
    void Coil(IBMode m, string name, int ms);
    void Paint(string lamp, int rgb);   // 0xRRGGBB, or -1: handed back to the game
    ICollection<string> GameModes();    // the game's modes running now
    long Setting(IBMode m, string key); // PAD-2367: a setting row of the mode's: its number, or the choice's place
    void Hold(IBMode m, bool on);       // PAD-2367: hold_ball, game_sounds (all or none), music_duck in %
    void Heard(IBMode m, bool on);
    void Duck(IBMode m, int keep);
    long AllPlayed(IBMode m);           // PAD-2367: how many of its start_all modes the player has played
    void Redraw();
    // PAD-2369
    void OnlineAdd(IBMode m, string count, long n);
    void Flippers();                    // BPlayer.FlippersOff() may have changed
    bool VideoPlaying();                // a video mode plays
    void MenuHold(IBMode m, bool on);   // the ball held while a menu is open
    void Clip(IBMode m, string file, bool loop);          // over the whole screen; null: off
    Action GameShow(IBMode m, string name, Action over);  // -> what stops it; throws when it cannot play
    bool HasLamp(string name);          // PAD-2495
    int SwitchOn(string name);          // PAD-2691: is the switch made: 1, 0, or -1 not known
}

public class BadProgram : Exception { public BadProgram(string s) : base(s) { } }

public class BVal { public string W; public long N; public int Op; public BVal A, B; }
public class BCond { public string W; public int Op; public long N; public BVal A, B; public BCond X, Y; public int[] Sw; }
public class BStmt {
    public string W;
    public long[] I = new long[0];
    public string T, T2;
    public bool Has;
    public BVal V;
    public BCond C;
    public List<BStmt> Then, Else;
    public List<int> Ids;
}
public class BHat { public string W; public int[] I = new int[0]; public List<List<int>> Steps; }
public class BScript { public BHat Hat; public List<BStmt> Body; }

public class BMenu { public int Hold, Sel, Secs, Rgb; public string Title; public List<string> Items; }   // PAD-2369
public class BMenuOpen { public List<string> Heads; public IBMode M; public int K, Sel; public double Until; public bool Held; public string[] Btn; public BMenu D; public Action<int> Done; }
public class BMenuView { public string Title; public List<KeyValuePair<string, bool>> Rows; public int Rgb, Secs; }
public class BGauge { public IBMode M; public int Pips, Rgb, Lit; }

public class BHeld { public string Owner; public bool Run; public int Rgb = -1, Blink; public double[] Fade; }
public class BShow { public int Fx, C1, C2, Ms, Size; public List<int> Ids; public double T0; public bool Run; }

// One mode's blocks: what its .blk says and where it is.
// PAD-2133: saved progress, tools/jjp_emu/padsaved.h in C# (the same file, the same rules; padblocks_proc.py's
// SavedStore is its Python twin).  A blocks variable whose reset is "saved" (each player's) or "saved_all"
// (everyone's) is kept over games and power cycles in pad_saved.progress beside pad_settings.cfg.  One line a value,
// "<owner> <key> <value>"; owner m (everyone's) or p1..p4 (that player slot's).  Kept whole in memory and written
// whole (.new, synced, renamed) 2 s after the first change.  A changed value moves to the end; when the file would
// pass 16 KB the lines at the front, the values longest unchanged, make room.
public class SavedStore {
    public const int Max = 16384, KeyMax = 48;
    public const double Flush = 2.0;
    public string Path;
    readonly List<string> lines = new List<string>();
    readonly Action<string> log;
    readonly Func<double> now;
    double dirtyAt = -1;
    int gen = 1;

    [DllImport("libc.so.6", EntryPoint = "rename")] static extern int CRename(string from, string to);
    [DllImport("libc.so.6", EntryPoint = "open")] static extern int COpen(string path, int flags);
    [DllImport("libc.so.6", EntryPoint = "fsync")] static extern int CFsync(int fd);
    [DllImport("libc.so.6", EntryPoint = "close")] static extern int CClose(int fd);

    public SavedStore(Action<string> log, Func<double> now) { this.log = log ?? (s => { }); this.now = now; }

    public int Stamp { get { return gen; } }
    public int Count { get { return lines.Count; } }
    public IList<string> Lines { get { return lines.AsReadOnly(); } }

    public static bool KeyOk(string k) {
        if (string.IsNullOrEmpty(k) || k.Length >= KeyMax) return false;
        foreach (char c in k)
            if (!((c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') || "_.:-".IndexOf(c) >= 0)) return false;
        return true;
    }

    static string Owner(int p) { return p <= 0 ? "m" : "p" + Math.Min(p, 99).ToString(CultureInfo.InvariantCulture); }

    int Size() { int n = 0; foreach (var x in lines) n += x.Length + 1; return n; }

    // The store's file, read once: how many values it holds (-1: none yet).
    public int Load(string path) {
        Path = path; lines.Clear(); dirtyAt = -1;
        byte[] raw;
        try {
            using (var f = System.IO.File.OpenRead(path)) {
                raw = new byte[(int)Math.Min(Max, f.Length)];
                int got = 0, r;
                while (got < raw.Length && (r = f.Read(raw, got, raw.Length - got)) > 0) got += r;
                if (got < raw.Length) Array.Resize(ref raw, got);
            }
        } catch (Exception) {
            log("saved progress: nothing saved yet (" + path + ")");
            return -1;
        }
        string text = Encoding.ASCII.GetString(raw);
        if (text.Length > 0 && !text.EndsWith("\n")) text = text.Substring(0, text.LastIndexOf('\n') + 1);   // a torn last line
        int n = text.Count(c => c == '\n');
        foreach (var x in text.Split('\n').Take(n)) if (x.Length > 0) lines.Add(x);
        log("saved progress: " + n + " values read from " + path);
        return n;
    }

    int Find(string head, out long v) {
        v = 0;
        for (int i = 0; i < lines.Count; i++) {
            string ln = lines[i];
            if (!ln.StartsWith(head, StringComparison.Ordinal) || ln.Length <= head.Length) continue;
            string w = ln.Substring(head.Length);
            if (w.IndexOf(' ') >= 0) continue;
            string d = w.StartsWith("-") ? w.Substring(1) : w;
            if (d.Length == 0 || !d.All(c => c >= '0' && c <= '9')) continue;
            if (long.TryParse(w, NumberStyles.AllowLeadingSign, CultureInfo.InvariantCulture, out v)) return i;
        }
        return -1;
    }

    // Player p's (0: everyone's) value of key, or dflt.
    public long Get(string key, int p, long dflt) {
        if (Path == null || !KeyOk(key)) return dflt;
        long v;
        return Find(Owner(p) + " " + key + " ", out v) >= 0 ? v : dflt;
    }

    // Player p's (0: everyone's) key is v from now: written 2 s after the first change.
    public void Put(string key, int p, long v) {
        if (Path == null || !KeyOk(key)) return;
        string head = Owner(p) + " " + key + " ";
        long was;
        if (Find(head, out was) >= 0 && was == v) return;
        string line = head + v.ToString(CultureInfo.InvariantCulture);
        lines.RemoveAll(x => x.StartsWith(head, StringComparison.Ordinal));
        while (lines.Count > 0 && Size() + line.Length + 1 > Max) lines.RemoveAt(0);
        lines.Add(line);
        if (dirtyAt < 0) dirtyAt = now();
    }

    public void Write(string why) {
        dirtyAt = -1;
        if (Path == null) return;
        string tmp = Path + ".new";
        try {
            string dir = System.IO.Path.GetDirectoryName(Path);
            if (!string.IsNullOrEmpty(dir)) System.IO.Directory.CreateDirectory(dir);
            var bytes = Encoding.ASCII.GetBytes(string.Concat(lines.Select(x => x + "\n").ToArray()));
            using (var f = new System.IO.FileStream(tmp, System.IO.FileMode.Create, System.IO.FileAccess.Write)) {
                f.Write(bytes, 0, bytes.Length);
                f.Flush(true);
            }
            bool moved = false;
            try { moved = CRename(tmp, Path) == 0; } catch (Exception) { }
            if (!moved) {
                if (System.IO.File.Exists(Path)) System.IO.File.Delete(Path);
                System.IO.File.Move(tmp, Path);
            }
            try {
                int fd = COpen(string.IsNullOrEmpty(dir) ? "." : dir, 0);
                if (fd >= 0) { CFsync(fd); CClose(fd); }
            } catch (Exception) { }
        } catch (Exception e) {
            log("saved progress: FAIL - " + Path + " cannot be written (" + e.Message + "); the changes are lost at power-off");
            return;
        }
        log("saved progress: written (" + lines.Count + " values, " + why + ")");
    }

    // Every value gone (the Saved Progress row read Clear), written at once.
    public void Clear(string why) { lines.Clear(); gen++; Write(why); }

    public void Tick() { if (dirtyAt >= 0 && now() - dirtyAt >= Flush) Write("changed"); }
}

public class BProgram {
    public const int WhenRunning = 0, WhenIdle = 1, WhenAny = 2;
    public const int RMode = 0, RKept = 1, RSaved = 2, RSavedAll = 3;     // PAD-2133: bvars' resets
    public string Name;
    public List<bool> Kept = new List<bool>();
    public List<int> Reset = new List<int>();                            // PAD-2133: each variable's 0-3
    public List<long> Start = new List<long>();                          // PAD-2266: where each starts (bstart)
    public long StartOf(int i) { return i < Start.Count ? Start[i] : 0; }
    public Dictionary<int, string> SKey = new Dictionary<int, string>();  // PAD-2133: a saved one's key (bsave)
    public int SvP = -9, SvStamp;                                        // PAD-2133: read for whom, at which Clear
    public Dictionary<int, long> SvLast = new Dictionary<int, long>();
    public int NTimers;
    public List<string> Files = new List<string>();
    public CodeRun Code;                 // PAD-2495: the mode's own code, over a program that is empty
    public List<int> Stock = new List<int>();
    public Dictionary<string, List<string>> Names = new Dictionary<string, List<string>> {
        { "bsw", new List<string>() }, { "blamp", new List<string>() }, { "bcoil", new List<string>() },
        { "bsnd", new List<string>() }, { "bgm", new List<string>() }, { "bset", new List<string>() },
        { "bgshow", new List<string>() } };
    public const int MenusMax = 2, MenuItemsMax = 12, MenuRows = 6, HoldNone = 2;     // PAD-2369
    public List<BMenu> Menus = new List<BMenu>();
    public int[] Buttons = new int[0];                  // left, right, Action: places in bsw
    public bool Watching;                               // a script waits for a variable's change
    public long[] Last, Picked;                         // each variable at the last look; each menu's last choice
    public long[] VRes = new long[3];                   // the last video mode: won, score, paid
    public bool FlipOff;
    public Dictionary<string, Action> GShows = new Dictionary<string, Action>();
    public List<BScript> Scripts = new List<BScript>();
    public int NCombos;
    public int NWatch;                                  // PAD-2392: a watched build (Try it): how many blocks,
    public string WKey;                                 // and the name of its watch file (blk_<key>)
    // state
    public long[] Var;
    public double[] TEnd;
    public int[] CStep;
    public double[] CAt;
    public int Chain;
    public int[] Lit;                                   // switch, lamp, rgb, blink; null: not lit
    public Dictionary<int, BShow> Shows = new Dictionary<int, BShow>();
    public Dictionary<int, BHeld> Held = new Dictionary<int, BHeld>();
    public Dictionary<int, int> Painted = new Dictionary<int, int>();
    public Dictionary<int, long> Hits = new Dictionary<int, long>();
    public Dictionary<int, double> EveryNext = new Dictionary<int, double>();
    public HashSet<int> LeftDone = new HashSet<int>();
    public SortedDictionary<int, KeyValuePair<string, int>> Lines = new SortedDictionary<int, KeyValuePair<string, int>>();
    public double AwardUntil;
    public long? Prog;
    public bool PanelOn = true, Ending;
    public int Depth;

    public static readonly string[] WORDS = {
        "start", "end", "shot", "anyshot", "switch", "every", "left", "played", "ballend", "drain", "timer", "combo",
        "startm", "endm", "addt", "sett", "setl", "mb", "save", "score", "set", "chg", "if", "gsnd", "lamp",
        "lampoff", "title", "coil", "log", "light", "unlight", "alloff", "fade", "show", "showoff", "sethits",
        "tstart", "tstop", "words", "hud", "ctr", "award", "panel", "snd", "music", "clip",
        "n", "v", "h", "sc", "tot", "sl", "b", "p", "tl", "cc", "cs", "o",
        "cmp", "and", "or", "not", "run", "can", "lit", "stock", "pl", "f",
        "pick", "fx", "gshow", "gauge", "prog", "mopen", "mclose", "pk", "place", "pass",
        "startn", "endn",                                   // PAD-2240
        "logn",                                             // PAD-2413
        "at",                                               // PAD-2392: Try it: this block runs now
        "st", "ap",
        "hold", "hear", "duck",                             // PAD-2367: a setting row of the mode's, its start_all modes played
        "vchg", "vdone", "vres", "vplay", "onadd", "flip",              // PAD-2369
        "drop",                                                                // PAD-2691
        "saver", "saveoff", "saved", "saveon",                          // PAD-2743
        "dhit",                                                         // PAD-2789
        "dst" };                                                        // PAD-2748

    public BProgram(string text, string name) {
        Name = name;
        var lines = text.Replace("\r", "").Split('\n');
        for (int n = 0; n < lines.Length; n++) {
            var toks = lines[n].Split(new[] { ' ', '\t' }, StringSplitOptions.RemoveEmptyEntries);
            if (toks.Length == 0 || toks[0].StartsWith("#")) continue;
            var x = new Toks(toks, 1);
            try {
                string k = toks[0];
                if (k == "bvars") {
                    Reset = toks.Skip(1).Select(w => w == "0" ? RMode : w == "2" ? RSaved : w == "3" ? RSavedAll : RKept).ToList();
                    Kept = Reset.Select(r => r != RMode).ToList();
                } else if (k == "bstart") {
                    Start = toks.Skip(1).Select(w => long.Parse(w, CultureInfo.InvariantCulture)).ToList();
                } else if (k == "bsave") {                                // PAD-2133: <variable> <key>
                    int i = x.Int();
                    string key = x.I < toks.Length ? x.Word() : "";
                    if (i < 0 || !SavedStore.KeyOk(key)) throw new BadProgram("bsave wants <variable> <key>");
                    SKey[i] = key;
                }
                else if (k == "bwatch") {                                 // PAD-2392: <blocks> <key>
                    NWatch = x.Int();
                    WKey = x.I < toks.Length ? x.Word() : "";
                    if (NWatch < 1 || NWatch > 65536 || !SavedStore.KeyOk(WKey)) throw new BadProgram("bwatch wants <blocks> <key>");
                }
                else if (k == "btimers") NTimers = x.Int();
                else if (k == "bfile") Files.Add(x.Text());
                else if (Names.ContainsKey(k)) Names[k] = toks.Skip(1).Select(Untext).ToList();
                else if (k == "bbuttons") Buttons = new[] { x.Int(), x.Int(), x.Int() };      // PAD-2369
                else if (k == "bmenu") Menus.Add(ReadMenu(x));
                else if (k == "bstock") Stock = toks.Skip(1).Select(w => int.Parse(w, CultureInfo.InvariantCulture)).ToList();
                else if (k == "bs") {
                    var hat = ReadHat(x);
                    var body = Body(x);
                    if (x.I != toks.Length) throw new BadProgram((toks.Length - x.I) + " words left over");
                    Scripts.Add(new BScript { Hat = hat, Body = body });
                } else throw new BadProgram("an unknown line " + k);
            } catch (BadProgram e) { throw new BadProgram("line " + (n + 1) + ": " + e.Message); }
            catch (FormatException) { throw new BadProgram("line " + (n + 1) + ": not a number"); }
        }
        if (Menus.Count > MenusMax) throw new BadProgram(Menus.Count + " menus: " + MenusMax + " at most");
        Watching = Scripts.Any(sc => sc.Hat.W == "vchg");
        NCombos = 1 + Scripts.Where(s => s.Hat.W == "combo").Select(s => s.Hat.I[0]).DefaultIfEmpty(-1).Max();
        ClearGame();
    }

    // A new game: every variable where it starts, nothing lit, no timer, nothing held.
    public void ClearGame() {
        Var = new long[Kept.Count];
        for (int i = 0; i < Var.Length; i++) Var[i] = StartOf(i);
        Last = (long[])Var.Clone(); Picked = new long[Menus.Count]; VRes = new long[3]; FlipOff = false;     // PAD-2369
        SvP = -9;                                       // PAD-2133: its saved values read again
        TEnd = new double[NTimers];
        CStep = new int[NCombos]; CAt = new double[NCombos]; Chain = 0;
        Lit = null;
        Shows.Clear(); Held.Clear(); Painted.Clear(); Hits.Clear(); EveryNext.Clear(); LeftDone.Clear(); Lines.Clear();
        AwardUntil = 0; Prog = null; PanelOn = true; Ending = false; Depth = 0;
    }

    public string NameOf(string table, long i) {
        var l = Names[table];
        return i >= 0 && i < l.Count ? l[(int)i] : null;
    }

    // ------------------------------------------------------------------ reading
    public static string Untext(string tok) {
        if (!tok.StartsWith("'")) throw new BadProgram("not a text: " + tok);
        string s = tok.Substring(1);
        var raw = new List<byte>();
        for (int i = 0; i < s.Length; ) {
            int v;
            if (s[i] == '%' && i + 3 <= s.Length &&
                int.TryParse(s.Substring(i + 1, 2), NumberStyles.HexNumber, CultureInfo.InvariantCulture, out v)) {
                raw.Add((byte)v); i += 3; continue;
            }
            raw.AddRange(Encoding.UTF8.GetBytes(s[i].ToString()));
            i++;
        }
        return Encoding.UTF8.GetString(raw.ToArray());
    }

    class Toks {
        public string[] T; public int I;
        public Toks(string[] t, int i) { T = t; I = i; }
        public string Word() { if (I >= T.Length) throw new BadProgram("the line ends too soon"); return T[I++]; }
        public int Int() {
            string w = Word(); long v;
            if (!long.TryParse(w, NumberStyles.Integer, CultureInfo.InvariantCulture, out v)) throw new BadProgram("not a number: " + w);
            return (int)Math.Max(int.MinValue, Math.Min(int.MaxValue, v));
        }
        public long Long() {
            string w = Word(); long v;
            if (!long.TryParse(w, NumberStyles.Integer, CultureInfo.InvariantCulture, out v)) throw new BadProgram("not a number: " + w);
            return v;
        }
        public string Text() { return Untext(Word()); }
    }

    // bmenu <hold> <default> <seconds> <colour> <n> <title> <item>...
    static BMenu ReadMenu(Toks x) {
        var m = new BMenu { Hold = x.Int(), Sel = x.Int(), Secs = Math.Max(3, Math.Min(60, x.Int())), Rgb = x.Int() & 0xffffff };
        int n = x.Int();
        if (n < 1 || n > MenuItemsMax) throw new BadProgram("a menu of " + n + " choices");
        m.Title = x.Text();
        m.Items = new List<string>();
        for (int i = 0; i < n; i++) m.Items.Add(x.Text());
        return m;
    }

    static BVal Val(Toks x) {
        string w = x.Word();
        if (w == "n") return new BVal { W = w, N = x.Long() };
        if (w == "v" || w == "h" || w == "tl" || w == "cs" || w == "pk" || w == "st" || w == "vres") return new BVal { W = w, N = x.Int() };
        if (w == "sc" || w == "tot" || w == "sl" || w == "b" || w == "p" || w == "cc" || w == "ap") return new BVal { W = w };
        if (w == "o") { int op = x.Int(); var a = Val(x); var b = Val(x); return new BVal { W = w, Op = op, A = a, B = b }; }
        throw new BadProgram("not a value: " + w);
    }

    static BCond Cond(Toks x) {
        string w = x.Word();
        if (w == "cmp") { int op = x.Int(); var a = Val(x); var b = Val(x); return new BCond { W = w, Op = op, A = a, B = b }; }
        if (w == "and" || w == "or") { var a = Cond(x); var b = Cond(x); return new BCond { W = w, X = a, Y = b }; }
        if (w == "not") return new BCond { W = w, X = Cond(x) };
        if (w == "run" || w == "can" || w == "lit" || w == "stock" || w == "f" || w == "vplay" || w == "saveon") return new BCond { W = w };
        if (w == "pl") return new BCond { W = w, N = x.Int() };
        if (w == "dst") {                    // PAD-2748: up (0), partly down (1) or down (2)?, how many switches, then each: switch, made = down?
            var c = new BCond { W = w, N = x.Int() }; var l = new List<int>();
            for (int n = x.Int(); n > 0; n--) { l.Add(x.Int()); l.Add(x.Int()); }
            c.Sw = l.ToArray();
            return c;
        }
        throw new BadProgram("not a condition: " + w);
    }

    static BStmt Stmt(Toks x) {
        string w = x.Word();
        var s = new BStmt { W = w };
        switch (w) {
            case "startm": case "endm": case "unlight": case "alloff": case "pass": case "saveoff": return s;
            case "addt": case "sett": case "setl": case "score": case "prog": s.V = Val(x); return s;
            case "at": s.I = new long[] { x.Int() }; return s;                 // PAD-2392: block N runs now
            case "mb": case "coil": case "clip": s.I = new long[] { x.Int(), x.Int() }; return s;
            case "tstop": case "showoff": case "save": case "gsnd": case "lampoff": case "panel": case "snd": case "music":
            case "hold": case "hear": case "duck":           // PAD-2367
            case "mopen": case "mclose": case "gshow": case "flip":      // PAD-2369
                s.I = new long[] { x.Int() }; return s;
            case "set": case "chg": case "sethits": case "tstart": s.I = new long[] { x.Int() }; s.V = Val(x); return s;
            case "drop": {                                   // PAD-2691: up?, how many coils, then each: coil, made = down?, how many switches, them
                var l = new List<long> { x.Int(), x.Int() };
                for (long u = l[1]; u > 0; u--) {
                    l.Add(x.Int()); l.Add(x.Int());
                    int n = x.Int(); l.Add(n);
                    for (int k = 0; k < n; k++) l.Add(x.Int());
                }
                s.I = l.ToArray(); return s;
            }
            case "if": s.C = Cond(x); s.Then = Body(x); s.Else = Body(x); return s;
            case "lamp": case "fade": s.I = new long[] { x.Int(), x.Int(), x.Int() }; return s;
            case "saver": {                  // PAD-2743: seconds, flash ms, grace ms, manual, keep, at most, its lamps
                s.I = new long[6];
                for (int i = 0; i < 6; i++) s.I[i] = x.Int();
                s.Ids = new List<int>();
                for (int i = x.Int(); i > 0; i--) s.Ids.Add(x.Int());
                return s;
            }
            case "light": s.I = new long[] { x.Int(), x.Int(), x.Int(), x.Int() }; return s;
            case "title": case "hud": s.T = x.Text(); s.Has = x.Int() != 0; s.V = Val(x); return s;
            case "words": s.T = x.Text(); s.Has = x.Int() != 0; s.V = Val(x); s.I = new long[] { x.Int() }; return s;
            case "log": s.T = x.Text(); return s;
            case "gauge": s.I = new long[] { x.Int(), x.Int() }; s.V = Val(x); return s;      // PAD-2369: pips, colour, how many are lit
            case "onadd": case "logn": s.T = x.Text(); s.V = Val(x); return s;      // PAD-2413: a number, by its name
            case "startn": case "endn": s.T = x.Text(); return s;     // PAD-2240: another of your modes, by file name
            case "ctr": s.I = new long[] { x.Int() }; s.T = x.Text(); s.V = Val(x); return s;
            case "award": s.T = x.Text(); s.Has = x.Int() != 0; s.V = Val(x); s.T2 = x.Text(); s.I = new long[] { x.Int() }; return s;
            case "show": {
                var v = new long[7];
                for (int i = 0; i < 7; i++) v[i] = x.Int();
                s.I = v.Take(6).ToArray();
                s.Ids = new List<int>();
                for (long i = 0; i < v[6]; i++) s.Ids.Add(x.Int());
                return s;
            }
        }
        throw new BadProgram("a block this runtime does not play: " + w);
    }

    static List<BStmt> Body(Toks x) {
        int n = x.Int();
        if (n < 0 || n > 4096) throw new BadProgram("a body of " + n + " blocks");
        var l = new List<BStmt>();
        for (int i = 0; i < n; i++) l.Add(Stmt(x));
        return l;
    }

    static BHat ReadHat(Toks x) {
        string w = x.Word();
        if (w == "start" || w == "end" || w == "anyshot" || w == "ballend" || w == "drain" || w == "vdone") return new BHat { W = w };
        if (w == "switch" || w == "every" || w == "left" || w == "timer" || w == "place" || w == "pick" || w == "saved") return new BHat { W = w, I = new[] { x.Int() } };
        if (w == "shot" || w == "played") return new BHat { W = w, I = new[] { x.Int(), x.Int() } };
        if (w == "vchg") return new BHat { W = w, I = new[] { x.Int(), x.Int(), x.Int(), x.Int() } };     // PAD-2369
        if (w == "dhit") {                   // PAD-2789: when, how many switches, then each: switch, made = down?
            var l = new List<int> { x.Int() };
            for (int n = x.Int(); n > 0; n--) { l.Add(x.Int()); l.Add(x.Int()); }
            return new BHat { W = w, I = l.ToArray() };
        }
        if (w == "combo") {
            int c = x.Int(), ms = x.Int(), when = x.Int(), n = x.Int();
            var steps = new List<List<int>>();
            for (int i = 0; i < n; i++) {
                int k = x.Int();
                var st = new List<int>();
                for (int j = 0; j < k; j++) st.Add(x.Int());
                steps.Add(st);
            }
            return new BHat { W = w, I = new[] { c, ms, when }, Steps = steps };
        }
        throw new BadProgram("a When block this runtime does not play: " + w);
    }
}

// Every blocks mode of the folder, played over the host.
// PAD-2392: one watched mode's file blk_<key> in the folder PAD_BLK_DIR (its layout: tools/jjp_emu/blk_rt.h): which of
// its blocks run, its values, and the wait before a block the helper (tools/blkwatch_core.py) asks for. Only the
// emulator sets PAD_BLK_DIR, and only Try it's build has the ids: a machine's modes do none of this.
public class BWatch {
    [DllImport("libc.so.6", EntryPoint = "open")] static extern int COpen(string path, int flags);
    [DllImport("libc.so.6", EntryPoint = "close")] static extern int CClose(int fd);
    [DllImport("libc.so.6", EntryPoint = "chmod")] static extern int CChmod(string path, int mode);
    [DllImport("libc.so.6", EntryPoint = "mmap")]
    static extern IntPtr CMap(IntPtr at, IntPtr len, int prot, int flags, int fd, IntPtr off);

    public static readonly Dictionary<BProgram, BWatch> All = new Dictionary<BProgram, BWatch>();
    static BWatch first;                        // whose word 14 the clock reads: the helper keeps it alike in each
    static double last;
    const int HoldMs = 2000;
    readonly IBMode m;
    readonly BProgram b;
    readonly IntPtr map;
    readonly int n, vars;
    int seq;

    public static void Open(List<IBMode> modes, IBlocksHost h) {
        All.Clear();
        first = null;
        string dir = Environment.GetEnvironmentVariable("PAD_BLK_DIR");
        if (string.IsNullOrEmpty(dir)) return;
        foreach (var m in modes.Where(x => x.Blocks.NWatch > 0)) {
            try {
                var w = new BWatch(m, dir);
                All[m.Blocks] = w;
                if (first == null) first = w;
                w.Say(h);
                w.Put(0, 0x424c4b57);
            } catch (Exception e) { h.Log(m.BName + ": its blocks can not be watched: " + e.Message); }
        }
    }

    // PAD-2746: the mode has another program: its file is made again, and keeps the time the game stood still.
    public static void Again(IBMode m, BProgram old, IBlocksHost h) {
        BWatch was;
        if (!All.TryGetValue(old, out was)) return;
        int stood = was.Word(14);
        All.Remove(old);
        var w = new BWatch(m, Environment.GetEnvironmentVariable("PAD_BLK_DIR"));
        w.Put(14, stood);
        All[m.Blocks] = w;
        if (first == was) first = w;
        w.Say(h);
        w.Put(0, 0x424c4b57);
    }

    BWatch(IBMode m, string dir) {
        this.m = m;
        b = m.Blocks;
        n = b.NWatch;
        vars = (64 + 4 * (n + b.TEnd.Length) + 7) & ~7;
        int size = vars + 8 * b.Var.Length;
        string path = System.IO.Path.Combine(dir, "blk_" + b.WKey);
        if (System.IO.File.Exists(path)) System.IO.File.Delete(path);
        System.IO.File.WriteAllBytes(path, new byte[size]);
        CChmod(path, 438);                                               // 0666
        int fd = COpen(path, 2);
        if (fd < 0) throw new System.IO.IOException("no " + path);
        map = CMap(IntPtr.Zero, new IntPtr(size), 3, 1, fd, IntPtr.Zero);  // read and write, shared
        CClose(fd);
        if (map == new IntPtr(-1)) throw new System.IO.IOException("no map of " + path);
        Put(1, 1); Put(2, n); Put(3, b.Var.Length); Put(4, b.TEnd.Length); Put(6, -1);
    }

    void Put(int word, int v) { Marshal.WriteInt32(map, 4 * word, v); }
    int Word(int word) { return Marshal.ReadInt32(map, 4 * word); }

    // The host's clock without what the game stood still (word 14); the host reads its clock before it asks here.
    public static double Clock(double t) {
        if (first == null) return t;
        last = Math.Max(last, t - (uint)first.Word(14) / 1000.0);
        return last;
    }

    // The mode's values, as they are now.
    public void Say(IBlocksHost h) {
        double now = h.Now();
        for (int i = 0; i < b.TEnd.Length; i++)
            Put(16 + n + i, b.TEnd[i] == 0 ? -1 : (int)Math.Min(int.MaxValue, Math.Max(0, (b.TEnd[i] - now) * 1000)));
        for (int i = 0; i < b.Var.Length; i++) Marshal.WriteInt64(map, vars + 8 * i, b.Var[i]);
        Put(5, m.BRunning ? 1 : 0);
        Put(6, m.BRunning && m.BSeconds > 0 ? (int)Math.Ceiling(m.BLeft) : -1);
        Put(7, Math.Max(0, h.Player()));
        Put(8, ++seq);
        Put(10, unchecked((int)(uint)((long)(now * 1000) & 0xffffffffL)));
    }

    // Block k runs now; held before it when the helper asked for that, two seconds at most with nobody there.
    public void At(IBMode mode, int k, IBlocksHost h) {
        if (k < 0 || k >= n) return;
        Put(16 + k, Word(16 + k) + 1);
        Put(9, k);
        if (Word(12) != 1) return;
        Say(h);
        Put(12, 0);
        Put(13, k + 1);
        var t0 = DateTime.UtcNow;
        double was = 0;
        while (Word(13) != 0 && was >= 0 && was < HoldMs) {
            System.Threading.Thread.Sleep(1);
            was = (DateTime.UtcNow - t0).TotalMilliseconds;
        }
        Put(13, 0);
    }
}

public class BPlayer {
    public const string OwnLamp = "lamp", OwnLit = "lit";
    public const int Shows = 8, LineWords = 0, LineHud = 1, LineAward = 5, LineAwardSub = 6;
    readonly IBlocksHost h;
    internal IBlocksHost Host { get { return h; } }
    public List<IBMode> Modes;
    readonly List<IBMode> coded;                                 // PAD-2495: those with code of their own (PadCode.cs)
    public bool Paused;                                          // PAD-2495: the modes' clocks stand still: no tick()
    public List<IBMode> Every;                                   // PAD-2240: every mode, for startn / endn
    readonly HashSet<string> played = new HashSet<string>();    // "<player>|<game mode>"
    HashSet<string> gmRunning;
    int lastBalls = -1;
    bool ballDone;
    double polled, paintedAt = -1;

    public BPlayer(IBlocksHost host, IEnumerable<IBMode> modes) {
        h = host;
        Every = modes.ToList();
        Modes = Every.Where(m => m.Blocks != null).ToList();
        BWatch.Open(Modes, h);
        coded = Modes.Where(m => m.Blocks.Code != null).ToList();
        foreach (var m in coded) m.Blocks.Code.Attach(this, m);
    }

    // ------------------------------------------------------------------ PAD-2746: a changed mode, while the game runs
    // In a run Try it watches, blkwatch_core.py puts a mode's changed program in the watch files' folder as
    // live_<key>.swap: a number on the first line, then the .blk's lines. It is taken when the mode is not running, and
    // live_<key>.done says what became of it: "<number> ok", "<number> wait" (after its run) or "<number> no <why>".
    DateTime liveAt = DateTime.MinValue;
    readonly Dictionary<string, string> liveHad = new Dictionary<string, string>(), liveSaid = new Dictionary<string, string>();

    void LiveLook() {
        if (BWatch.All.Count == 0 || (DateTime.UtcNow - liveAt).TotalMilliseconds < 400) return;
        liveAt = DateTime.UtcNow;
        string dir = Environment.GetEnvironmentVariable("PAD_BLK_DIR");
        foreach (var m in Modes) {
            if (!BWatch.All.ContainsKey(m.Blocks)) continue;
            string key = m.Blocks.WKey, at = System.IO.Path.Combine(dir, "live_" + key), had, n, said, why;
            if (!System.IO.File.Exists(at + ".swap")) continue;
            try {
                using (var f = new System.IO.StreamReader(at + ".swap", Encoding.UTF8)) {
                    n = (f.ReadLine() ?? "").Trim();
                    if (n.Length == 0 || (liveHad.TryGetValue(key, out had) && had == n)) continue;
                    said = n + " wait";
                    if (!m.BRunning) {
                        why = LiveTake(m, f.ReadToEnd());
                        said = n + (why.Length == 0 ? " ok" : " no " + why);
                        liveHad[key] = n;
                        h.Log(m.BName + ": " + (why.Length == 0 ? "its changed rules are in" : "its changed rules not taken: " + why));
                    }
                }
                if (liveSaid.TryGetValue(key, out had) && had == said) continue;
                liveSaid[key] = said;
                System.IO.File.WriteAllText(at + ".done", said + "\n");
            } catch (Exception e) { h.Log(m.BName + ": its changed rules can not be read: " + e.Message); }
        }
    }

    // The mode's program for text's -> "", or why it keeps the one it has. Its variables start again; saved ones stay.
    string LiveTake(IBMode m, string text) {
        BProgram b, old = m.Blocks;
        try { b = new BProgram(text, m.BName); } catch (Exception e) { return "its blocks can not be read: " + e.Message; }
        if (b.NWatch < 1 || b.WKey != old.WKey) return "it is another mode's";
        if (b.SKey.Count > 0 && Store == null) return "it saves a variable between games now";
        string why = h.Take(m, null);
        if (b.Scripts.Any(s => s.Hat.W == "place") && why.Length > 0) return why;
        Saved(Up());
        GameShowsOff(m);
        LetGo(m);
        foreach (var k in old.Painted.Keys.ToList()) h.Paint(old.NameOf("blamp", k), -1);
        h.Take(m, b);
        BWatch.Again(m, old, h);
        Saved(Up());
        h.Redraw();
        return "";
    }

    // ------------------------------------------------------------------ PAD-2133: saved progress
    public SavedStore Store;                 // null when the Saved Progress row is off
    public Func<int> PlayerUp;               // the player up (1..), 0 when no game is on; null: h.Player()

    internal int Up() { return PlayerUp != null ? PlayerUp() : h.Player(); }

    // pbblocks.h pb_saved: what each mode's saved variables became is put in the store (a "saved" one as the player's
    // it was read for, a "saved_all" one as everyone's), then, for another player p (0: none up) or after a Clear,
    // they are read again.
    public void Saved(int p) {
        var st = Store;
        if (st == null) return;
        foreach (var m in Modes) {
            var b = m.Blocks;
            if (b.SKey.Count == 0) continue;
            if (b.SvP != -9 && b.SvStamp == st.Stamp) {
                foreach (var kv in b.SKey) {
                    int i = kv.Key;
                    long last;
                    if (i >= b.Var.Length || (b.SvLast.TryGetValue(i, out last) ? last : 0) == b.Var[i]) continue;
                    if (b.Reset[i] == BProgram.RSaved && b.SvP <= 0) continue;
                    st.Put(kv.Value, b.Reset[i] == BProgram.RSavedAll ? 0 : b.SvP, b.Var[i]);
                    b.SvLast[i] = b.Var[i];
                }
            }
            if (p != b.SvP || b.SvStamp != st.Stamp) {
                foreach (var kv in b.SKey) {
                    int i = kv.Key;
                    if (i >= b.Var.Length) continue;
                    if (b.Reset[i] == BProgram.RSavedAll) b.Var[i] = st.Get(kv.Value, 0, b.StartOf(i));
                    else if (b.Reset[i] == BProgram.RSaved) b.Var[i] = p > 0 ? st.Get(kv.Value, p, b.StartOf(i)) : b.StartOf(i);
                    b.SvLast[i] = b.Last[i] = b.Var[i];        // PAD-2369: read, not changed
                }
                if (p > 0 && p != b.SvP) h.Log("modes: " + m.BName + ": saved progress of player " + p + " read");
                b.SvP = p; b.SvStamp = st.Stamp;
            }
        }
        st.Tick();
    }

    // The game is over: the last player's saved values are put in the store, then none are read.
    public void GameEnd() {
        if (Store == null) return;
        Saved(Up());
        foreach (var m in Modes) m.Blocks.SvP = -9;
        Saved(0);
    }

    static string ShowOwner(long s) { return "show" + s; }

    public static string Commas(long v) { return v.ToString("N0", CultureInfo.InvariantCulture); }

    public static string WithNumber(string text, bool has, long v) {
        if (!has) return text;
        return text.Length > 0 ? text + " " + Commas(v) : Commas(v);
    }

    static double Tri(double t) { t -= Math.Floor(t); return 1.0 - Math.Abs(2.0 * t - 1.0); }

    public static int Mix(int a, int b, double f) {
        f = Math.Max(0.0, Math.Min(1.0, f));
        int o = 0;
        foreach (int sh in new[] { 16, 8, 0 }) {
            int ca = (a >> sh) & 255, cb = (b >> sh) & 255;
            o |= ((int)(ca + (cb - ca) * f) & 255) << sh;
        }
        return o;
    }

    static bool When(int when, bool ran) {
        return when == BProgram.WhenAny || (when == BProgram.WhenRunning && ran) || (when == BProgram.WhenIdle && !ran);
    }

    // ------------------------------------------------------------------ a walk
    void Run(IBMode m, List<BStmt> body) {
        var b = m.Blocks;
        if (b.Depth > 8) { h.Log(m.BName + ": blocks run inside each other too deep: left"); return; }
        b.Depth++;
        try { foreach (var s in body) Stmt(m, s); }
        catch (Exception e) { h.Log(m.BName + ": a block failed: " + e.Message); }
        finally { b.Depth--; }
    }

    void Hat(IBMode m, string kind) {
        foreach (var s in m.Blocks.Scripts.ToList()) if (s.Hat.W == kind) Run(m, s.Body);
    }

    internal long Val(IBMode m, BVal v) {
        var b = m.Blocks;
        switch (v.W) {
            case "n": return v.N;
            case "v": return v.N >= 0 && v.N < b.Var.Length ? b.Var[v.N] : 0;
            case "h": { long x; return b.Hits.TryGetValue((int)v.N, out x) ? x : 0; }
            case "sc": return m.BMade;
            case "tot": return m.BTotal;
            case "sl": return !m.BRunning || m.BSeconds <= 0 ? 0 : Math.Max(0, (long)Math.Ceiling(m.BLeft - 1e-6));
            case "b": return Math.Max(1, h.Balls());
            case "p": return h.Player();
            case "st": return h.Setting(m, b.NameOf("bset", v.N));      // PAD-2367
            case "ap": return h.AllPlayed(m);
            case "pk": return v.N >= 0 && v.N < b.Picked.Length ? b.Picked[v.N] : 0;      // PAD-2369
            case "vres": return v.N >= 0 && v.N < 3 ? b.VRes[v.N] : 0;
            case "tl": {
                long k = v.N;
                if (k < 0 || k >= b.TEnd.Length || b.TEnd[k] == 0) return 0;
                return Math.Max(0, (long)((b.TEnd[k] - h.Now()) * 1000));
            }
            case "cc": return b.Chain;
            case "cs": return v.N >= 0 && v.N < b.CStep.Length ? b.CStep[v.N] : 0;
            case "o": {
                long a = Val(m, v.A), c = Val(m, v.B);
                switch (v.Op) {
                    case 0: return a + c;
                    case 1: return a - c;
                    case 2: return a * c;
                    case 3: return c == 0 ? 0 : c == -1 ? unchecked(-a) : a / c;
                    case 4: return a & c;                       // PAD-2267: bits
                    case 5: return a | c;
                    case 6: return a ^ c;
                    case 7: return a & ~c;
                    case 8: return c < 0 || c > 63 ? 0 : a << (int)c;
                    case 9: return c < 0 || c > 63 ? 0 : a >> (int)c;
                }
                return 0;
            }
        }
        return 0;
    }

    internal bool Cond(IBMode m, BCond c) {
        var b = m.Blocks;
        switch (c.W) {
            case "cmp": {
                long a = Val(m, c.A), d = Val(m, c.B);
                switch (c.Op) {
                    case 0: return a < d;
                    case 1: return a <= d;
                    case 2: return a == d;
                    case 3: return a != d;
                    case 4: return a >= d;
                    case 5: return a > d;
                }
                return false;
            }
            case "and": { bool x = Cond(m, c.X), y = Cond(m, c.Y); return x && y; }
            case "or": { bool x = Cond(m, c.X), y = Cond(m, c.Y); return x || y; }
            case "not": return !Cond(m, c.X);
            case "run": return m.BRunning;
            case "can": return !m.BRunning && h.CanStart(m);
            case "lit": return b.Lit != null;
            case "saveon": return SaveLit();      // PAD-2743
            case "dst": return DropState(m, c.Sw) == c.N;      // PAD-2748
            case "stock": {
                var on = h.GameModes();
                var hit = b.Stock.Select(g => b.NameOf("bgm", g)).Where(n => n != null && on.Contains(n))
                    .OrderBy(n => n, StringComparer.Ordinal).ToList();
                if (hit.Count > 0) h.Log(m.BName + ": the game's " + string.Join(", ", hit.ToArray()) + " running");
                return hit.Count > 0;
            }
            case "vplay": return h.VideoPlaying();
            case "pl": return played.Contains(h.Player() + "|" + b.NameOf("bgm", c.N));
        }
        return false;
    }

    void Line(IBMode m, int k, string text, int rgb = 0xffffff) {
        var b = m.Blocks;
        if (!string.IsNullOrEmpty(text)) b.Lines[k] = new KeyValuePair<string, int>(text, rgb);
        else b.Lines.Remove(k);
        h.Redraw();
    }

    internal void Stmt(IBMode m, BStmt s) {
        var b = m.Blocks;
        if (s.W == "at") {
            BWatch w;
            if (BWatch.All.TryGetValue(b, out w)) w.At(m, (int)s.I[0], h);
            return;
        }
        double now = h.Now();
        switch (s.W) {
            case "startm":
                if (!m.BRunning && !b.Ending && h.Playing() && h.CanStart(m)) h.Start(m, "its blocks");
                break;
            case "endm":
                if (m.BRunning) h.Stop(m, "its blocks");
                break;
            case "startn": case "endn": {                       // PAD-2240: another of your modes
                IBMode o = Every.FirstOrDefault(x => x.BFile != null && x.BFile.EndsWith(".mode")
                                                     && x.BFile.Substring(0, x.BFile.Length - 5) == s.T);
                if (o == null) { h.Log(m.BName + " asks for the mode " + s.T + ": no such mode"); break; }
                if (s.W == "endn") {
                    if (o.BRunning) { h.Log(m.BName + " ends the mode " + o.BName); h.Stop(o, "another mode"); }
                    break;
                }
                if (o.BRunning) break;
                if (h.Playing() && h.CanStart(o)) { h.Log(m.BName + " starts the mode " + o.BName); h.Start(o, "another mode"); }
                else h.Log(m.BName + " asks the mode " + o.BName + " to start: it cannot start now");
                break;
            }
            case "pass":                        // PAD-2042: Let the game's mode run
                if (placing) placePass = true;
                else h.Log(m.BName + ": Let the game's mode run outside a When the game starts one of its modes script: ignored");
                break;
            case "addt": {
                long v = Val(m, s.V);
                if (m.BRunning && m.BSeconds > 0) {
                    m.BSetLeft(Math.Max(0.0, m.BLeft + v));
                    if (v > 0) b.LeftDone.Clear();
                    h.Log(m.BName + ": " + (v >= 0 ? "+" : "") + v + " s, " + (long)m.BLeft + " left");
                    h.Redraw();
                }
                break;
            }
            case "sett": case "setl": {
                long v = Val(m, s.V);
                if (m.BRunning && (s.W == "sett" || m.BSeconds <= 0 || m.BLeft < v)) {
                    m.BSetLeft(Math.Max(0, v));
                    b.LeftDone.Clear();
                    h.Log(m.BName + ": " + v + " s left");
                    h.Redraw();
                }
                break;
            }
            case "mb": h.Multiball(m, (int)s.I[0], (int)s.I[1]); break;
            case "save": if (s.I[0] > 0) h.BallSave(m, (int)s.I[0]); break;
            case "saver": SaveStart(m, s); break;      // PAD-2743
            case "saveoff": SaveStop(m); break;
            case "score": {
                long v = Val(m, s.V);
                if (v > 0) {
                    long got = h.Award(v);
                    if (m.BRunning) m.BTotal += got;
                    h.Log(m.BName + ": its blocks scored " + got);
                    h.Redraw();
                }
                break;
            }
            case "set": case "chg": {
                long v = Val(m, s.V);
                long i = s.I[0];
                if (i >= 0 && i < b.Var.Length) b.Var[i] = s.W == "set" ? v : b.Var[i] + v;
                break;
            }
            case "if": Run(m, Cond(m, s.C) ? s.Then : s.Else); break;
            case "gsnd": { var n = b.NameOf("bsnd", s.I[0]); if (n != null) h.GameSound(m, n); break; }
            case "snd": if (s.I[0] >= 0 && s.I[0] < b.Files.Count) h.FileSound(m, b.Files[(int)s.I[0]]); break;
            case "music":
                if (m.BRunning) h.Music(m, s.I[0] >= 0 && s.I[0] < b.Files.Count ? b.Files[(int)s.I[0]] : null);
                break;
            case "lamp": Take(m, (int)s.I[0], OwnLamp, (int)s.I[1], (int)s.I[2]); break;
            case "lampoff": Give(m, (int)s.I[0], null, false); break;
            case "fade": {
                var held = Take(m, (int)s.I[0], OwnLamp);
                if (held != null) {
                    held.Fade = new double[] { held.Rgb >= 0 ? held.Rgb : 0, s.I[1], now, now + Math.Max(1, s.I[2]) / 1000.0 };
                    held.Blink = 0;
                }
                break;
            }
            case "light": {
                int sw = (int)s.I[0], lamp = (int)s.I[1];
                if (b.Lit != null && b.Lit[1] != lamp) Give(m, -1, OwnLit, false);
                b.Lit = new[] { sw, lamp, (int)s.I[2], (int)s.I[3] };
                if (!m.BRunning) Take(m, lamp, OwnLit, (int)s.I[2], (int)s.I[3], false);
                h.Log(m.BName + " lit to start at " + b.NameOf("bsw", sw) + " (lamp " + b.NameOf("blamp", lamp) + ")");
                break;
            }
            case "unlight":
                if (b.Lit != null) { b.Lit = null; Give(m, -1, OwnLit, false); h.Log(m.BName + " no longer lit"); }
                break;
            case "alloff":
                b.Shows.Clear();
                foreach (var k in b.Held.Where(kv => kv.Value.Owner != OwnLit).Select(kv => kv.Key).ToList()) Give(m, k, null, false);
                h.Log(m.BName + ": lights off");
                break;
            case "show": {
                long sh = s.I[0];
                if (sh >= 0 && sh < Shows) {
                    string own = ShowOwner(sh);
                    Give(m, -1, own, false);
                    var got = s.Ids.Where(i => Take(m, i, own, 0, 0) != null).ToList();
                    b.Shows[(int)sh] = new BShow { Fx = (int)s.I[1], C1 = (int)s.I[2], C2 = (int)s.I[3], Ms = (int)Math.Max(50, s.I[4]),
                        Size = (int)Math.Max(1, s.I[5]), Ids = got, T0 = now, Run = m.BRunning };
                    h.Log(m.BName + ": light show " + (sh + 1) + ", effect " + s.I[1] + " on " + got.Count + " lamps");
                }
                break;
            }
            case "showoff":
                if (b.Shows.Remove((int)s.I[0])) Give(m, -1, ShowOwner(s.I[0]), false);
                break;
            case "sethits": b.Hits[(int)s.I[0]] = Val(m, s.V); break;
            case "tstart": {
                long ms = Val(m, s.V);
                if (s.I[0] >= 0 && s.I[0] < b.TEnd.Length) b.TEnd[s.I[0]] = now + Math.Max(1, ms) / 1000.0;
                break;
            }
            case "tstop": if (s.I[0] >= 0 && s.I[0] < b.TEnd.Length) b.TEnd[s.I[0]] = 0; break;
            case "title": m.BTitle = WithNumber(s.T, s.Has, Val(m, s.V)); h.Redraw(); break;
            case "words": {
                string t = WithNumber(s.T, s.Has, Val(m, s.V));
                Line(m, LineWords, t, (int)s.I[0]);
                h.Log(m.BName + ": words \"" + t + "\"");
                break;
            }
            case "hud": {
                string t = WithNumber(s.T, s.Has, Val(m, s.V));
                Line(m, LineHud, t);
                h.Log(m.BName + ": screen text \"" + t + "\"");
                break;
            }
            case "ctr":
                if (s.I[0] >= 1 && s.I[0] <= 3) Line(m, 1 + (int)s.I[0], WithNumber(s.T, true, Val(m, s.V)));
                break;
            case "award": {
                string t = WithNumber(s.T, s.Has, Val(m, s.V));
                Line(m, LineAward, t, 0xffd000);
                Line(m, LineAwardSub, s.T2);
                b.AwardUntil = now + s.I[0] / 1000.0;
                h.Log(m.BName + ": award \"" + t + "\" \"" + s.T2 + "\" for " + s.I[0] + " ms");
                break;
            }
            case "panel":
                b.PanelOn = s.I[0] != 0;
                h.Log(m.BName + ": the panel " + (b.PanelOn ? "shown" : "hidden"));
                h.Redraw();
                break;
            case "prog":
                b.Prog = Val(m, s.V);
                h.Log(m.BName + ": the panel shows " + b.Prog);
                h.Redraw();
                break;
            case "coil": { var n = b.NameOf("bcoil", s.I[0]); if (n != null) h.Coil(m, n, (int)s.I[1]); break; }
            case "drop":                                      // PAD-2691
                for (int u = 0, p = 2; u < s.I[1]; u++) {
                    var dc = b.NameOf("bcoil", s.I[p]); int k = (int)s.I[p + 2];
                    var sw = new List<string>();
                    for (int z = 0; z < k; z++) sw.Add(b.NameOf("bsw", s.I[p + 3 + z]));
                    if (dc != null) DropAsk(m, s.I[0] != 0, dc, s.I[p + 1] != 0, sw);
                    p += 3 + k;
                }
                break;
            case "hold": h.Hold(m, s.I[0] != 0); break;      // PAD-2367
            case "hear": h.Heard(m, s.I[0] != 0); break;
            case "duck": h.Duck(m, (int)s.I[0]); break;
            // PAD-2369
            case "onadd": { long v = Val(m, s.V); if (v > 0 && s.T.Length > 0) h.OnlineAdd(m, s.T, v); break; }
            case "flip": {
                bool off = s.I[0] == 0 && !b.Ending;
                if (off == b.FlipOff) break;
                b.FlipOff = off;
                h.Log(m.BName + ": the flippers " + (off ? "off" : "back on"));
                h.Flippers();
                break;
            }
            case "gauge": {
                if (b.Ending) break;
                int pips = (int)Math.Max(1, Math.Min(12, s.I[0]));
                Gauge = new BGauge { M = m, Pips = pips, Rgb = (int)s.I[1] & 0xffffff, Lit = (int)Math.Max(0, Math.Min(pips, Val(m, s.V))) };
                h.Redraw();
                break;
            }
            case "mopen": if (!b.Ending) MenuOpen(m, (int)s.I[0]); break;
            case "mclose":
                if (Menu != null && Menu.M == m && Menu.K == s.I[0]) { h.Log(m.BName + ": menu " + (Menu.K + 1) + " closed"); MenuEnd(); }
                break;
            case "clip":
                if (s.I[0] < 0 || s.I[0] >= b.Files.Count) ClipOff(m);
                else if (!b.Ending) {
                    clip = m;
                    h.Log(m.BName + ": clip " + b.Files[(int)s.I[0]] + " over the screen, " + (s.I[1] != 0 ? "looping" : "once"));
                    h.Clip(m, b.Files[(int)s.I[0]], s.I[1] != 0);
                }
                break;
            case "gshow": { var n = b.NameOf("bgshow", s.I[0]); if (n != null && !b.Ending) GameShow(m, n); break; }
            case "log": h.Log(m.BName + " says: " + s.T); break;
            case "code": if (b.Code != null) b.Code.PlaceOf(s.T); break;      // PAD-2495
            case "logn": h.Log(m.BName + " says: " + s.T + " = " + Val(m, s.V)); break;
        }
    }

    // ------------------------------------------------------------------ PAD-2369: menus, the gauge, clips, the flippers
    public BMenuOpen Menu;
    public BGauge Gauge;
    IBMode clip;

    // The game's own light show, once, from its start; the lamps go back to the game when it is over.
    void GameShow(IBMode m, string name) {
        var b = m.Blocks;
        Action old;
        if (b.GShows.TryGetValue(name, out old)) { b.GShows.Remove(name); old(); }
        double t0 = h.Now();
        Action over = () => {
            if (b.GShows.Remove(name)) h.Log(m.BName + ": the game's light show " + name + " over, " + (long)((h.Now() - t0) * 1000) + " ms");
        };
        try {
            b.GShows[name] = h.GameShow(m, name, over);
            h.Log(m.BName + ": the game's light show " + name + " started");
        } catch (Exception e) { h.Log(m.BName + ": the game's light show " + name + " did not start: " + e.Message); }
    }

    void GameShowsOff(IBMode m) {
        var b = m.Blocks;
        foreach (var kv in b.GShows.ToList()) {
            b.GShows.Remove(kv.Key);
            try { kv.Value(); } catch (Exception e) { h.Log(m.BName + ": the game's light show " + kv.Key + ": " + e.Message); }
            h.Log(m.BName + ": the game's light show " + kv.Key + " stopped");
        }
    }

    // What the mode has on the screen, and the flippers, given back.
    void LetGo(IBMode m) {
        var b = m.Blocks;
        if (Menu != null && Menu.M == m && Menu.K >= 0) { h.Log(m.BName + ": menu " + (Menu.K + 1) + " closed"); MenuEnd(); }
        if (Gauge != null && Gauge.M == m) { Gauge = null; h.Redraw(); }
        ClipOff(m);
        if (b.FlipOff) { b.FlipOff = false; h.Log(m.BName + ": the flippers back on"); h.Flippers(); }
    }

    void ClipOff(IBMode m) {
        if (clip != m || m == null) return;
        clip = null;
        h.Clip(m, null, false);
        h.Log(m.BName + ": the clip off");
        h.Redraw();
    }

    // A clip played once has played.
    public void ClipOver() { ClipOff(clip); }

    // Whether a mode of ours wants the flippers off now.
    public bool FlippersOff() { return (Menu != null && Menu.Held) || Modes.Any(m => m.Blocks.FlipOff); }

    void MenuOpen(IBMode m, int k) {
        var b = m.Blocks;
        if (k < 0 || k >= b.Menus.Count) return;
        string no = Menu != null ? "another is open" : h.VideoPlaying() ? "a video mode is playing" : !h.Playing() ? "no ball is in play" : null;
        if (no != null) { h.Log(m.BName + ": menu " + (k + 1) + " not opened: " + no); return; }
        var btn = b.Buttons.Select(i => b.NameOf("bsw", i)).ToArray();
        if (btn.Length != 3 || btn.Contains(null)) { h.Log(m.BName + ": no buttons for a menu"); return; }
        var d = b.Menus[k];
        bool held = d.Hold != BProgram.HoldNone;
        Menu = new BMenuOpen { M = m, K = k, D = d, Sel = Math.Max(0, Math.Min(d.Items.Count - 1, d.Sel - 1)), Btn = btn, Until = h.Now() + d.Secs, Held = held };
        h.Log(m.BName + ": menu " + (k + 1) + " \"" + d.Title + "\" open, " + d.Items.Count + " choice(s), " +
              (held ? "the ball held (the flippers and coils off)" : "the flippers still flip"));
        if (held) { h.MenuHold(m, true); h.Flippers(); }
        h.Redraw();
    }

    // PAD-2493: the list a start shot opens (starts_on = select). It is no mode's: K is -1, and done(place) gets the pick.
    public void ListOpen(IBMode m, string title, List<string> items, int rgb, string[] btn, int secs, bool held, Action<int> done, List<string> heads = null) {
        Menu = new BMenuOpen { Heads = heads, M = m, K = -1, D = new BMenu { Title = title, Items = items, Rgb = rgb, Secs = secs }, Btn = btn, Until = h.Now() + secs, Held = held, Done = done };
        if (held) { h.MenuHold(m, true); h.Flippers(); }
        h.Redraw();
    }

    public void ListClose(string why) {
        if (Menu == null || Menu.K >= 0) return;
        h.Log((Menu.Heads != null ? "character list" : "mode list") + ": closed, nothing picked (" + why + ")");
        MenuEnd();
    }

    void MenuEnd() {
        var mn = Menu;
        Menu = null;
        if (mn.Held) { h.MenuHold(mn.M, false); h.Flippers(); }
        h.Redraw();
    }

    public void MenuPick() {
        var mn = Menu;
        if (mn.K < 0) { MenuEnd(); mn.Done(mn.Sel); return; }
        var b = mn.M.Blocks;
        b.Picked[mn.K] = mn.Sel + 1;
        h.Log(mn.M.BName + ": menu " + (mn.K + 1) + ": picked " + (mn.Sel + 1) + " \"" + b.Menus[mn.K].Items[mn.Sel] + "\"");
        MenuEnd();
        foreach (var sc in b.Scripts.ToList()) if (sc.Hat.W == "pick" && sc.Hat.I[0] == mn.K) Run(mn.M, sc.Body);
    }

    // A switch that is the open menu's button: no shot, combo or start of ours.
    public bool MenuTakes(string name) { return Menu != null && Array.IndexOf(Menu.Btn, name) >= 0; }

    // A menu button pressed: true when the game must not see it.
    public bool MenuDown(string name) {
        if (!MenuTakes(name)) return false;
        var mn = Menu;
        int at = Array.IndexOf(mn.Btn, name);
        bool hide = at == 2 || mn.Held;
        if (at == 2) MenuPick();
        else {
            int n = mn.D.Items.Count;
            mn.Sel = (mn.Sel + (at == 1 ? 1 : n - 1)) % n;
            h.Redraw();
        }
        return hide;
    }

    public void MenuTick(double now) {
        if (Menu == null) return;
        string what = Menu.Heads != null ? "character list" : Menu.K < 0 ? "mode list" : Menu.M.BName + ": menu " + (Menu.K + 1);
        if (h.VideoPlaying()) { h.Log(what + " closed: a video mode plays"); MenuEnd(); }
        else if (now >= Menu.Until) { h.Log(what + ": the menu's time ran out"); MenuPick(); }
    }

    // What the open menu shows now, or null.
    public BMenuView MenuView() {
        if (Menu == null) return null;
        var d = Menu.D;
        int n = d.Items.Count, top = Math.Max(0, Math.Min(Menu.Sel - BProgram.MenuRows / 2, n - BProgram.MenuRows));
        var v = new BMenuView { Title = Menu.Heads != null ? Menu.Heads[Menu.Sel] : d.Title, Rgb = d.Rgb, Secs = (int)Math.Max(0, Math.Ceiling(Menu.Until - h.Now())), Rows = new List<KeyValuePair<string, bool>>() };
        for (int i = top; i < Math.Min(n, top + BProgram.MenuRows); i++) v.Rows.Add(new KeyValuePair<string, bool>(d.Items[i], i == Menu.Sel));
        return v;
    }

    // A video mode of this mode's was played to its end: its result, then the mode's When blocks for it.
    public void VideoDone(IBMode m, bool won, long score, long paid) {
        if (m.Blocks == null) return;
        m.Blocks.VRes = new[] { won ? 1L : 0L, score, paid };
        h.Log(m.BName + ": its video mode is over: " + (won ? "won" : "lost") + ", score " + score + ", paid " + paid);
        Hat(m, "vdone");
    }

    // When a variable changes: every change since the last look, then the scripts.
    void VarChanges(IBMode m, bool up) {
        var b = m.Blocks;
        if (!b.Watching) return;
        var was = b.Last;
        b.Last = (long[])b.Var.Clone();
        if (!up) return;
        bool run = m.BRunning;
        var hits = b.Scripts.Where(sc => {
            var i = sc.Hat.I;
            return sc.Hat.W == "vchg" && i[0] >= 0 && i[0] < was.Length && was[i[0]] != b.Last[i[0]] &&
                   (i[1] == 0 || b.Last[i[0]] == i[2]) && When(i[3], run);
        }).ToList();
        foreach (var sc in hits) Run(m, sc.Body);
    }

    // ------------------------------------------------------------------ lamps
    BHeld Take(IBMode m, int lamp, string owner, int rgb = -1, int blink = 0, bool? run = null) {
        var b = m.Blocks;
        if (b.NameOf("blamp", lamp) == null) return null;
        BHeld held;
        if (!b.Held.TryGetValue(lamp, out held)) b.Held[lamp] = held = new BHeld();
        held.Owner = owner; held.Run = run ?? m.BRunning; held.Fade = null;
        if (rgb >= 0) { held.Rgb = rgb; held.Blink = blink; }
        PaintOne(m, lamp, held, h.Now());
        return held;
    }

    void Give(IBMode m, int lamp, string owner, bool runOnly) {
        var b = m.Blocks;
        foreach (var k in b.Held.Keys.ToList()) {
            var v = b.Held[k];
            if ((lamp >= 0 && k != lamp) || (owner != null && v.Owner != owner) || (runOnly && !v.Run)) continue;
            b.Held.Remove(k);
            if (b.Painted.Remove(k)) h.Paint(b.NameOf("blamp", k), -1);
        }
    }

    void PaintOne(IBMode m, int k, BHeld v, double now) {
        var b = m.Blocks;
        int rgb = v.Rgb >= 0 ? v.Rgb : 0;
        var f = v.Fade;
        if (f != null) {
            rgb = Mix((int)f[0], (int)f[1], f[3] > f[2] ? (now - f[2]) / (f[3] - f[2]) : 1.0);
            if (now >= f[3]) { v.Fade = null; v.Rgb = rgb = (int)f[1]; }
        }
        if (v.Blink != 0 && ((long)(now * v.Blink * 2)) % 2 != 0) rgb = 0;
        int was;
        if (!b.Painted.TryGetValue(k, out was) || was != rgb) {
            b.Painted[k] = rgb;
            h.Paint(b.NameOf("blamp", k), rgb);
        }
    }

    void PaintShows(IBMode m, double now) {
        var b = m.Blocks;
        foreach (var kv in b.Shows) {
            var w = kv.Value;
            double t = (now - w.T0) * 1000.0 / w.Ms;
            t -= Math.Floor(t);
            int n = w.Ids.Count, cnt = (int)(t * (n + 1));
            for (int k = 0; k < n; k++) {
                int c = w.C2;
                switch (w.Fx) {
                    case 0: c = 0; break;
                    case 1: c = w.C1; break;
                    case 2: { int head = (int)(t * n); if ((((head - k) % n) + n) % n < w.Size) c = w.C1; break; }
                    case 3: c = Mix(w.C2, w.C1, Tri(t - (double)k / n)); break;
                    case 4: c = k < cnt ? w.C1 : w.C2; break;
                    case 5: c = k < n - cnt ? w.C1 : w.C2; break;
                    case 6: c = Mix(w.C2, w.C1, Tri(t)); break;
                }
                BHeld held;
                if (b.Held.TryGetValue(w.Ids[k], out held) && held.Owner == ShowOwner(kv.Key)) { held.Rgb = c; held.Blink = 0; }
            }
        }
    }

    // ------------------------------------------------------------------ the runtime's moments
    // The mode starts: what was its last run starts again, then its start scripts.
    public void Started(IBMode m) {
        var b = m.Blocks;
        double now = h.Now();
        for (int i = 0; i < b.Var.Length; i++) if (!b.Kept[i]) b.Var[i] = b.Last[i] = b.StartOf(i);
        b.Hits.Clear(); b.LeftDone.Clear(); b.EveryNext.Clear();
        for (int i = 0; i < b.Scripts.Count; i++)
            if (b.Scripts[i].Hat.W == "every") b.EveryNext[i] = now + b.Scripts[i].Hat.I[0] / 1000.0;
        b.Prog = null; b.PanelOn = true;
        if (b.Lit != null) { b.Lit = null; Give(m, -1, OwnLit, false); }
        if (b.Code != null) { b.Code.Started(now); b.Code.Start(); }     // PAD-2495
        Hat(m, "start");
    }

    // The mode ends: its end scripts, then what it took while it ran goes back.
    public void Ended(IBMode m, string why) {
        var b = m.Blocks;
        b.Ending = true;
        try { if (b.Code != null) b.Code.End(why ?? "completion"); Hat(m, "end"); } finally { b.Ending = false; }
        foreach (var s in b.Shows.Where(kv => kv.Value.Run).Select(kv => kv.Key).ToList()) b.Shows.Remove(s);
        GameShowsOff(m);
        Give(m, -1, null, true);
        b.Lines.Clear();
        b.AwardUntil = 0; b.Prog = null; b.PanelOn = true;
        LetGo(m);
    }

    public void AnyShot(IBMode m, string name) {
        if (!m.BRunning) return;
        if (m.Blocks.Code != null) m.Blocks.Code.Scored(name);
        Hat(m, "anyshot");
    }

    // PAD-2495: a hit while m runs, before the form sees it -> whether its code took it.
    public bool CodeShot(IBMode m, string name) {
        var b = m.Blocks;
        if (b == null || b.Code == null) return false;
        var names = b.Names["bsw"];
        int sw = names.IndexOf(name);
        if (sw < 0) { names.Add(name); sw = names.Count - 1; }
        long x; b.Hits.TryGetValue(sw, out x); b.Hits[sw] = x + 1;
        return b.Code.Shot(name);
    }

    void CodeTick(double now, bool inGame) {
        foreach (var m in coded) {
            var c = m.Blocks.Code;
            if (inGame && now >= c.NextAlways) { c.NextAlways = now + 0.095; c.Always(); }
            if (m.BRunning && !Paused && Menu == null && now >= c.NextTick) { c.NextTick = now + 0.095; c.Tick(); }
        }
    }

    // A switch made while a ball is in play; ran: the modes that ran before the switch.
    public void Switch(string name, ICollection<IBMode> ran) {
        double now = h.Now();
        foreach (var m in Modes) {
            var b = m.Blocks;
            bool was = ran.Contains(m);
            if (b.Code != null) {                // PAD-2495: its hits while it runs were CodeShot's
                if (!was && !m.BRunning) b.Code.Idle(name);
                continue;
            }
            int sw = b.Names["bsw"].IndexOf(name);
            if (was && sw >= 0) { long x; b.Hits.TryGetValue(sw, out x); b.Hits[sw] = x + 1; }
            foreach (var sc in b.Scripts.ToList()) {
                var hh = sc.Hat;
                if (hh.W == "shot" && hh.I[0] == sw && sw >= 0 && When(hh.I[1], was)) Run(m, sc.Body);
                else if (hh.W == "switch" && When(hh.I[0], was)) Run(m, sc.Body);
                else if (hh.W == "dhit" && sw >= 0 && When(hh.I[0], was) && DropOf(hh, sw, 1) && !Knocking(name)) Run(m, sc.Body);
                else if (hh.W == "combo" && When(hh.I[2], was) && sw >= 0) {
                    int c = hh.I[0], p = b.CStep[c];
                    if (p < hh.Steps.Count && hh.Steps[p].Contains(sw)) p++;
                    else if (hh.Steps[0].Contains(sw)) p = 1;
                    else continue;
                    b.CAt[c] = now;
                    if (p >= hh.Steps.Count) {
                        b.CStep[c] = 0;
                        b.Chain++;
                        h.Log(m.BName + ": combo " + (c + 1) + " made (chain " + b.Chain + ")");
                        Run(m, sc.Body);
                    } else b.CStep[c] = p;
                }
            }
            if (b.Lit != null && !m.BRunning && sw == b.Lit[0] && h.Playing() && h.CanStart(m)) {
                h.Log(m.BName + ": its lit switch " + name + ": start");
                h.Start(m, "its lit switch");
            }
        }
    }

    public void BallEnd() {
        if (ballDone) return;
        ballDone = true;
        ballNo++;
        SaveOver("the ball ended");          // PAD-2743
        Saved(Up());                         // PAD-2133: what the ball's player saved, before and after its hats
        foreach (var m in Modes) {
            var b = m.Blocks;
            b.CStep = new int[b.CStep.Length];
            b.Chain = 0;
            if (b.Code != null) b.Code.Ball("end");
            Hat(m, "ballend");
            LetGo(m);                        // PAD-2369
        }
        Saved(Up());
    }

    HashSet<string> GmNames() {
        var names = new HashSet<string>();
        foreach (var m in Modes) names.UnionWith(m.Blocks.Names["bgm"]);
        return names;
    }

    // A ball starts. The game's modes count from the game's start (none running), so one the game
    // starts with the ball, a moment before this, still counts as started.
    public void BallStart() {
        ballDone = false;
        lastBalls = -1;
        if (gmRunning == null && (coded.Count > 0 || GmNames().Count > 0)) gmRunning = new HashSet<string>();
        Saved(Up());                         // PAD-2133: the ball's player's saved values
        foreach (var m in coded) m.Blocks.Code.Ball("start");
    }

    // ------------------------------------------------------------------ PAD-2743: a mode's ball save
    // With its light, its grace, its limit and its stop. The game's own ball save does the saving: its timer is kept at
    // what ours has left, light and grace together, and a longer one of the game's own goes on when ours is over. The
    // light is ours for as long as it runs: lit, blinking at the end, dark in the grace.
    class Saver { public IBMode M; public List<string> Lamps; public double Flash, Grace, End, GameEnd; public long Most, N; public bool Hand; public int State = -1; }
    Saver sv;

    // whether one is on, as the light says: the grace is not told
    public bool SaveLit() { return sv != null && h.Now() < sv.End; }

    static string F(string f, params object[] a) { return string.Format(CultureInfo.InvariantCulture, f, a); }

    void SaveStart(IBMode m, BStmt s) {
        double now = h.Now();
        if (s.I[4] != 0 && SaveLit()) {
            h.Log(F("{0}: ball save: one is running with {1:0.0} s left, kept as it is", m.BName, sv.End - now));
            return;
        }
        if (s.I[0] < 1 || !h.InGame()) { h.Log(m.BName + ": ball save refused: no ball is in play"); return; }
        double gameEnd = now + h.BallSaveLeft();                   // the game's own, which ours never cuts short
        if (sv != null) { SaveLight(-1); gameEnd = sv.GameEnd; }
        sv = new Saver { M = m, Lamps = s.Ids.Select(l => m.Blocks.NameOf("blamp", l)).Where(n => n != null).ToList(),
                         Flash = s.I[1] / 1000.0, Grace = s.I[2] / 1000.0, Hand = s.I[3] != 0, Most = s.I[5], End = now + s.I[0], GameEnd = gameEnd };
        SaveAsk(now);
        h.Log(F("{0}: ball save {1} s, flashing its last {2} ms, grace {3} ms, light {4}, {5}{6}", m.BName, s.I[0], s.I[1], s.I[2],
            sv.Lamps.Count == 0 ? "none" : string.Join(", ", sv.Lamps.ToArray()), s.I[5] > 0 ? "at most " + s.I[5] + " saved" : "no limit",
            sv.Hand ? ", launched by the player" : ""));
        SaveTick(now);
    }

    // the game's saver to what is left of ours
    void SaveAsk(double now) {
        double want = Math.Max(sv.End + sv.Grace, sv.GameEnd) - now;
        if (Math.Abs(h.BallSaveLeft() - want) <= 0.05) return;
        h.BallSaveSet(want);
        if (h.BallSaveLeft() > want + 1.0) { h.BallSaveSet(0); h.BallSaveSet(want); }      // a game that only raises it
    }

    void SaveStop(IBMode m) {
        if (sv == null) return;
        double now = h.Now();
        if (sv.End > now + sv.Flash) { sv.End = now + sv.Flash; SaveAsk(now); }
        h.Log(F("{0}: ball save stopped: {1} ms of its light left, then {2} ms of grace", m.BName,
            (long)Math.Round(Math.Max(0.0, sv.End - now) * 1000), (long)Math.Round(sv.Grace * 1000)));
        SaveTick(now);
    }

    void SaveLight(int rgb) { foreach (var n in sv.Lamps) h.Paint(n, rgb); }

    void SaveTick(double now) {
        if (sv == null) return;
        double left = sv.End - now;
        if (left + sv.Grace <= 0.0) { SaveOver("its time is up"); return; }
        if (left > 0.0 && h.BallSaveLeft() < left - 1.0) SaveAsk(now);
        int state = left <= 0.0 ? 0 : left > sv.Flash ? 1 : 2 + (int)((long)(now * 8.0) % 2);
        if (state == sv.State) return;
        int was = sv.State;
        sv.State = state;
        if (Math.Min(state, 2) != Math.Min(was, 2)) h.Log("ball save: the light " + new[] { "is out", "is on", "blinks" }[Math.Min(state, 2)]);
        SaveLight(state == 1 || state == 3 ? 0xffffff : 0);
    }

    // the game gives a drained ball back, whoever's ball save it is
    public void BallSaved() {
        foreach (var m in Modes)
            foreach (var s in m.Blocks.Scripts.ToList())
                if (s.Hat.W == "saved" && When(s.Hat.I[0], m.BRunning)) Run(m, s.Body);
        if (sv == null) return;
        sv.N++;
        h.Log("ball save of " + sv.M.BName + ": ball " + sv.N + " saved");
        if (sv.Hand) h.BallSaveHand();
        if (sv.Most > 0 && sv.N >= sv.Most) SaveOver("its limit is reached");
        else SaveAsk(h.Now());           // a game whose save ends with the ball it gave back
    }

    void SaveOver(string why) {
        if (sv == null) return;
        SaveLight(-1);
        var was = sv;
        sv = null;
        if (why != "the ball ended") h.BallSaveSet(Math.Max(0.0, was.GameEnd - h.Now()));      // 0 ends its hidden grace too
        h.Log("ball save of " + was.M.BName + " over (" + why + "): " + was.N + " saved");
    }

    public void GameStart() {
        SaveOver("a new game");
        played.Clear();
        gmRunning = null;
        ballDone = false;
        foreach (var m in Modes) {
            var b = m.Blocks;
            foreach (var k in b.Painted.Keys.ToList()) h.Paint(b.NameOf("blamp", k), -1);
            GameShowsOff(m);
            LetGo(m);
            b.ClearGame();
        }
        Saved(Up());                         // PAD-2133: everyone's saved values, and player 1's
        foreach (var m in coded) m.Blocks.Code.Ball("game");
    }

    // ------------------------------------------------------------------ in the place of the game's modes (PAD-2042)
    // The glue holds one of the game's mode starts off and asks here first (Place); go starts it after all.
    bool placing, placePass;
    int ballNo;                          // one more at each ball's end
    class After { public string Name; public Action Go; public IBMode M; public int Ball; }
    readonly List<After> placeAfter = new List<After>();
    readonly Dictionary<string, IBMode> placeBy = new Dictionary<string, IBMode>();   // ours in a game mode's place

    bool Mine(BScript sc, BProgram b, IEnumerable<string> names) {
        if (sc.Hat.W != "place") return false;
        string n = b.NameOf("bgm", sc.Hat.I[0]);
        return n != null && names.Any(x => x != null && string.Equals(x, n, StringComparison.OrdinalIgnoreCase));
    }

    // Whether any mode has a When the game starts one of its modes script (for these names, if given).
    public bool Claims(params string[] names) {
        foreach (var m in Modes)
            foreach (var sc in m.Blocks.Scripts)
                if (sc.Hat.W == "place" && (names.Length == 0 || Mine(sc, m.Blocks, names))) return true;
        return false;
    }

    // The game is starting its mode (names: its class and its own name); the scripts that take its
    // place run first.  True: the game's start is held off (go starts it later, if a script let it run).
    public bool Place(string[] names, Action go) {
        string name = names[0];
        var mine = new List<KeyValuePair<IBMode, BScript>>();
        foreach (var m in Modes)
            foreach (var sc in m.Blocks.Scripts)
                if (Mine(sc, m.Blocks, names)) mine.Add(new KeyValuePair<IBMode, BScript>(m, sc));
        if (mine.Count == 0 || !h.InGame() || placing) return false;
        IBMode now;          // the game starts it again while ours runs in its place (or waits to): held off
        if (placeBy.TryGetValue(name.ToLowerInvariant(), out now) && (now.BRunning || placeAfter.Any(a => a.M == now))) {
            h.Log("the game's " + name + ": held off again, " + now.BName + " runs in its place");
            return true;
        }
        var before = new HashSet<IBMode>(Modes.Where(m => m.BRunning));
        bool passed;
        placing = true; placePass = false;
        try { foreach (var kv in mine) Run(kv.Key, kv.Value.Body); passed = placePass; }
        finally { placing = false; placePass = false; }
        var started = Modes.Where(m => m.BRunning && !before.Contains(m)).ToList();
        if (started.Count > 0) placeBy[name.ToLowerInvariant()] = started[0];
        if (passed && started.Count > 0) {
            h.Log("the game's " + name + " starts when " + started[0].BName + " ends (let run)");
            placeAfter.Add(new After { Name = name, Go = go, M = started[0], Ball = ballNo });
            return true;
        }
        if (passed) { h.Log("the game's " + name + ": let run now"); return false; }
        if (started.Count > 0) h.Log("the game's " + name + ": not started, " + started[0].BName + " runs in its place");
        else h.Log("the game's " + name + ": not started (its place script started nothing and did not let it run)");
        return true;
    }

    // True while a game mode held for ours starts late, its ball long in play (a glue may need to know)
    public static bool PlaceLate;

    void PlaceTick(bool inGame) {
        foreach (var a in placeAfter.ToList()) {
            if (a.M.BRunning) continue;
            placeAfter.Remove(a);
            if (!inGame || a.Ball != ballNo) {
                h.Log("the game's " + a.Name + ": not started after " + a.M.BName + " - the ball ended first");
                continue;
            }
            h.Log("the game's " + a.Name + " starts after " + a.M.BName + " (let run)");
            PlaceLate = true;
            try { a.Go(); } catch (Exception e) { h.Log("the game's " + a.Name + " did not start: " + e.Message); }
            finally { PlaceLate = false; }
        }
    }

    // PAD-2691: drop targets stood up, or knocked down.  One entry a coil, fired a third of a second apart so two never
    // pull at once; a coil at most once a second.  One already where it was asked to be is left alone, and one that did
    // not get there is tried again, three times in all.  Only with a ball in play and no tilt.
    class Drop { public IBMode M; public bool Up, DownIs; public string Coil; public List<string> Sw; public int Tries; public double Due; }
    List<Drop> drops = new List<Drop>();
    readonly Dictionary<string, double> dropLast = new Dictionary<string, double>();
    double dropGap;

    void DropAsk(IBMode m, bool up, string coil, bool downIs, List<string> sw) {
        drops.RemoveAll(d => d.Coil == coil || d.Sw.Intersect(sw).Any());     // the newest word on a target is the one that counts
        drops.Add(new Drop { M = m, Up = up, Coil = coil, DownIs = downIs, Sw = sw });
    }

    // PAD-2748: 0 every one of these targets is up, 2 every one is down, 1 some are; -1 not known (said once)
    bool dropSaid;
    int DropState(IBMode m, int[] sw) {
        int down = 0, n = sw.Length / 2;
        for (int k = 0; k < n; k++) {
            string name = m.Blocks.NameOf("bsw", sw[2 * k]);
            int on = name == null ? -1 : h.SwitchOn(name);
            if (on < 0) {
                if (!dropSaid) h.Log(m.BName + ": a drop target's switch is not known yet: it is neither up nor down");
                dropSaid = true;
                return -1;
            }
            if ((on == 1) == (sw[2 * k + 1] == 1)) down++;
        }
        return n == 0 ? -1 : down == n ? 2 : down > 0 ? 1 : 0;
    }

    // 1 its targets are where they were asked to be, 0 not, -1 nothing can tell
    int DropThere(Drop d) {
        if (d.Sw.Count == 0) return -1;
        int got = 1;
        foreach (var n in d.Sw) {
            int on = n == null ? -1 : h.SwitchOn(n);
            if (on < 0) return -1;
            if (((on == 1) == d.DownIs) == d.Up) got = 0;
        }
        return got;
    }

    // PAD-2789: a When a drop target is hit names this switch, one made while its target is down (1) or up (0)
    static bool DropOf(BHat hh, int sw, int downIs) {
        for (int k = 1; k + 1 < hh.I.Length; k += 2) if (hh.I[k] == sw && hh.I[k + 1] == downIs) return true;
        return false;
    }
    // a mode's own coil is knocking this target down: its switch is no ball's hit
    bool Knocking(string name) { return drops.Any(d => !d.Up && d.Tries > 0 && d.Sw.Contains(name)); }

    // The targets whose switch is made while they stand UP: a hit opens it, and the game reports only made switches, so
    // these are looked at.  A hit is one that stood for a tenth of a second and is now down; not known is no hit.
    // Judged by whether the mode ran at the look before, so a hit that starts it is not one while it runs.
    Dictionary<string, double> dropUp = new Dictionary<string, double>();     // switch -> up since
    HashSet<IBMode> dropRan = new HashSet<IBMode>();

    void DropHits(double now) {
        var looked = new Dictionary<string, bool>();                          // switch -> hit just now
        bool live = h.Playing();
        foreach (var m in Modes) {
            if (m.Blocks.Code != null) continue;
            var names = m.Blocks.Names["bsw"];
            foreach (var sc in m.Blocks.Scripts.ToList()) {
                var hh = sc.Hat;
                if (hh.W != "dhit") continue;
                for (int k = 1; k + 1 < hh.I.Length; k += 2) {
                    if (hh.I[k + 1] != 0 || hh.I[k] < 0 || hh.I[k] >= names.Count) continue;
                    string n = names[hh.I[k]];
                    bool hit;
                    if (!looked.TryGetValue(n, out hit)) {
                        int on = h.SwitchOn(n);
                        double since;
                        bool up = dropUp.TryGetValue(n, out since);
                        hit = live && on == 0 && up && now - since >= 0.1 && !Knocking(n);
                        if (on != 1) dropUp.Remove(n); else if (!up) dropUp[n] = now;
                        looked[n] = hit;
                    }
                    if (hit && When(hh.I[0], dropRan.Contains(m))) Run(m, sc.Body);
                }
            }
        }
        dropRan.Clear();
        foreach (var m in Modes) if (m.BRunning) dropRan.Add(m);
    }

    void DropTick(double now) {
        if (drops.Count == 0) return;
        bool live = h.Playing();
        foreach (var d in drops.ToList()) {
            string who = d.M.BName + ": drop targets, coil " + d.Coil + ": ", way = d.Up ? "up" : "down";
            if (!live) { h.Log(who + "left alone (no ball in play)"); drops.Remove(d); continue; }
            if (now < d.Due || now < dropGap) continue;
            int there = DropThere(d);
            if (there == 1 || (there < 0 && d.Tries > 0)) {
                h.Log(who + (there < 0 ? "asked " : d.Tries > 0 ? "" : "already ") + way);
                drops.Remove(d);
                continue;
            }
            if (d.Tries >= 3) { h.Log(who + "not " + way + " after 3 tries"); drops.Remove(d); continue; }
            double last;
            if (dropLast.TryGetValue(d.Coil, out last) && now - last < 1.0) continue;
            d.Tries++; d.Due = now + 1.0; dropGap = now + 0.3; dropLast[d.Coil] = now;
            h.Coil(d.M, d.Coil, 0);
        }
    }

    public void Tick() {
        LiveLook();
        foreach (var kv in BWatch.All) kv.Value.Say(h);
        double now = h.Now();
        if (now - paintedAt < 0.02) return;
        paintedAt = now;
        bool inGame = h.InGame();
        int balls = h.Balls();
        if (inGame && balls >= 0 && balls < lastBalls) foreach (var m in Modes) { if (m.Blocks.Code != null) m.Blocks.Code.Ball("drain"); Hat(m, "drain"); }
        lastBalls = balls;
        SaveTick(now);                       // PAD-2743
        DropTick(now);                       // PAD-2691
        DropHits(now);                       // PAD-2789
        if (inGame && now - polled >= 0.1) { polled = now; PollGameModes(); }
        if (placeAfter.Count > 0) PlaceTick(inGame);
        CodeTick(now, inGame);
        if (Store != null) Saved(Up());      // PAD-2133: a change put in the store; another player up
        MenuTick(now);                       // PAD-2369
        bool up = Up() > 0;
        foreach (var m in Modes) VarChanges(m, up);
        foreach (var m in Modes) {
            var b = m.Blocks;
            for (int k = 0; k < b.TEnd.Length; k++) {
                if (b.TEnd[k] != 0 && now >= b.TEnd[k]) {
                    b.TEnd[k] = 0;
                    h.Log(m.BName + ": timer " + (k + 1) + " ran out");
                    foreach (var sc in b.Scripts.ToList()) if (sc.Hat.W == "timer" && sc.Hat.I[0] == k) Run(m, sc.Body);
                }
            }
            foreach (var sc in b.Scripts)
                if (sc.Hat.W == "combo" && b.CStep[sc.Hat.I[0]] != 0 && (now - b.CAt[sc.Hat.I[0]]) * 1000.0 > sc.Hat.I[1]) {
                    b.CStep[sc.Hat.I[0]] = 0; b.Chain = 0;
                }
            if (m.BRunning) {
                for (int i = 0; i < b.Scripts.Count; i++) {
                    if (!m.BRunning) break;
                    var hh = b.Scripts[i].Hat;
                    double nx;
                    if (!b.EveryNext.TryGetValue(i, out nx)) nx = now;
                    if (hh.W == "every" && hh.I[0] > 0 && now >= nx) {
                        double nxt = nx + hh.I[0] / 1000.0;
                        b.EveryNext[i] = nxt >= now ? nxt : now + hh.I[0] / 1000.0;
                        Run(m, b.Scripts[i].Body);
                    } else if (hh.W == "left" && m.BSeconds > 0 && !b.LeftDone.Contains(i) && m.BLeft <= hh.I[0]) {
                        b.LeftDone.Add(i);
                        Run(m, b.Scripts[i].Body);
                    }
                }
            }
            if (b.AwardUntil != 0 && now >= b.AwardUntil) {
                b.AwardUntil = 0;
                b.Lines.Remove(LineAward); b.Lines.Remove(LineAwardSub);
                h.Redraw();
            }
            if (b.Lit != null && !m.BRunning && inGame && !b.Held.ContainsKey(b.Lit[1]))
                Take(m, b.Lit[1], OwnLit, b.Lit[2], b.Lit[3], false);
            PaintShows(m, now);
            foreach (var kv in b.Held.ToList()) PaintOne(m, kv.Key, kv.Value, now);
        }
    }

    void PollGameModes() {
        var names = GmNames();
        if (names.Count == 0 && coded.Count == 0) return;
        // PAD-2495: code hears of every one of the game's modes
        var on = new HashSet<string>(h.GameModes().Where(n => coded.Count > 0 || names.Contains(n)));
        if (gmRunning != null) {
            int up = h.Player();
            foreach (var n in on.Where(x => !gmRunning.Contains(x)).OrderBy(x => x, StringComparer.Ordinal).ToList()) {
                played.Add(up + "|" + n);
                h.Log("the game's " + n + " started");
                PlayedHat(n, 0);
            }
            foreach (var n in gmRunning.Where(x => !on.Contains(x)).OrderBy(x => x, StringComparer.Ordinal).ToList()) {
                h.Log("the game's " + n + " ended");
                PlayedHat(n, 1);
            }
        }
        gmRunning = on;
    }

    void PlayedHat(string name, int ended) {
        foreach (var m in coded) m.Blocks.Code.GameMode(name, ended == 0);
        foreach (var m in Modes)
            foreach (var sc in m.Blocks.Scripts.ToList())
                if (sc.Hat.W == "played" && m.Blocks.NameOf("bgm", sc.Hat.I[0]) == name && sc.Hat.I[1] == ended) Run(m, sc.Body);
    }

    // What the panel shows of a mode's blocks: the panel on, the number in place of its total (null: the
    // total), and the text lines by row.
    public static bool PanelOn(IBMode m) { return m.Blocks == null || m.Blocks.PanelOn; }
    public static long? Prog(IBMode m) { return m.Blocks == null ? null : m.Blocks.Prog; }
    public static List<KeyValuePair<string, int>> ScreenLines(IBMode m) {
        return m.Blocks == null ? new List<KeyValuePair<string, int>>() : m.Blocks.Lines.Values.ToList();
    }
}

}
