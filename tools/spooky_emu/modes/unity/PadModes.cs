// PadModes.cs - PAD's custom mode runtime for Spooky's Unity titles (PAD-1417, PAD-1418; the
// PAD-1387 probe made into the runtime).  The core is the same on every title; how it joins the
// game is one glue file per framework (build.sh <Managed> <out> <framework>):
//
//   glue_scooby.cs   Scooby-Doo               Machine / Modes / int[] messages / Callouts
//   glue_bj.cs       Beetlejuice              Machine / Modes / Message struct / Media
//   glue_pc.cs       Texas Chainsaw (-d:TCM), pinballController: sw_* / evt_* by reflection,
//                    Halloween, Ultraman      audioHelper.playVoice
//   glue_ed.cs       Evil Dead                ed: sw_any, callAll evt_*, audio.playVoice
//
// Every glue file gives the core the same static class Glue: Ready() (the game's modes are
// loaded), Ensure() (our mode is in the game's mode list, added again if the game dropped it),
// Poll() (state the game does not announce), the game's switches, its score and scoring call,
// its callouts, its lights and its modes.  The glue's Mode subclass hands the core the game's
// switch hits and ball messages.
//
// padunity.so calls Loader.Init() on a thread attached to the game's Mono domain: the update's
// launch line preloads it (Scooby-Doo), or the update's own Mono config maps a library the game
// loads to it (dllmap: the other titles).  Init only subscribes to Application.onBeforeRender;
// everything else happens on the main thread.  The modes are the folder beside this assembly
// (pad/modes: title.cfg + *.mode, the JJP keys tools/jjp_emu/MODES.md describes; the ones this
// runtime takes are mkspkmodes.py's KEYS):
//
//   start / start_count   the game's switches that start it, and how many hits it takes
//   shots / points        the switches that score while it runs, and what each scores
//   seconds               how long it runs (0: until the ball ends)
//   complete / complete_points   shots that complete it, and the bonus for that
//   sound_start/_shot/_complete/_end   the game's own callouts
//   title, panel, fonts, colors        a panel of ours over the game's screen, in its fonts
//
// Points go through the game's own scoring call; points_scale (title.cfg, from the port report)
// is what that call multiplies by (Scooby-Doo: x10), and the runtime asks for points / scale.
//
// PADMODES_PORT=<file>: also write the title's port report there and, at the first ball of a
// game, measure the points scale (one 1,000-point award) into it.  unity/rigrun.sh --port.
//
// Log: PADUNITY_LOG (default /game/logs/padunity.log), the same file padunity.so writes.
using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Runtime.CompilerServices;
using System.Runtime.InteropServices;
using System.Text;
using UnityEngine;
using UnityEngine.Networking;
using UnityEngine.UI;
using UnityEngine.Video;

namespace PadModes {

// PAD-2042: one of the game's own methods sent to a static method of ours with the same arguments
// (the instance first), so a mode of ours can hold the game's start of one of its modes off.  Mono
// compiles both to x86-64; the game's code starts with a jump to ours (movabs rax, ours; jmp rax).
// Ours calls the game's own through Call: the jump is out while it runs.  One thread (Unity's main).
public sealed class Detour {
    [DllImport("libc.so.6")] static extern int mprotect(IntPtr addr, UIntPtr len, int prot);
    readonly IntPtr at;
    readonly byte[] orig = new byte[12], jump = new byte[12];
    public readonly string Name;

    public Detour(MethodBase game, MethodBase ours) {
        Name = game.DeclaringType.Name + "." + game.Name;
        RuntimeHelpers.PrepareMethod(game.MethodHandle);
        RuntimeHelpers.PrepareMethod(ours.MethodHandle);
        at = game.MethodHandle.GetFunctionPointer();
        IntPtr to = ours.MethodHandle.GetFunctionPointer();
        if (at == IntPtr.Zero || to == IntPtr.Zero) throw new Exception(Name + ": no code");
        Marshal.Copy(at, orig, 0, 12);
        jump[0] = 0x48; jump[1] = 0xB8;
        BitConverter.GetBytes(to.ToInt64()).CopyTo(jump, 2);
        jump[10] = 0xFF; jump[11] = 0xE0;
        long page = at.ToInt64() & ~4095L;
        if (mprotect(new IntPtr(page), new UIntPtr((ulong)(at.ToInt64() + 12 - page)), 7) != 0)
            throw new Exception(Name + ": its code cannot be written");
        Marshal.Copy(jump, 0, at, 12);
    }

    // the game's own method, run as it was
    public void Call(Action a) {
        Marshal.Copy(orig, 0, at, 12);
        try { a(); } finally { Marshal.Copy(jump, 0, at, 12); }
    }

    // taken out for good: what was there before it runs again (PAD-2488).  The last one put in goes first
    public void Out() { Marshal.Copy(orig, 0, at, 12); }
}

// Unity's clock without what a watched run (PAD-2392: Try it, Pause) stood still: a machine's is Unity's own.
// PAD-2373: remote buttons.  The app, over the machine's own remote access, writes "<deadline> sure <button> ..." into
// Ctl and the game hears those buttons as pressed until the deadline (uptime in 1/100 s); what it is and why it is safe
// is told in tools/jjp_emu/pad_buttons.h, whose words this reads.  Off unless modes/buttons.cfg says "remote_buttons = on";
// the same file names the game's own switches ("enter = 91").  These cabinets have no coin door switch, so every press
// must say "sure": the app asks first whether somebody is at the machine.
public static class PadButtons {
    const string Ctl = "/dev/shm/pad-buttons", State = "/dev/shm/pad-buttons.state";
    const int MaxCs = 300;
    static readonly string[] Names = { "back", "minus", "plus", "enter", "start", "left", "right" };
    static readonly Dictionary<string, string> cfg = new Dictionary<string, string>();
    static readonly Dictionary<string, int> sw = new Dictionary<string, int>();
    static readonly HashSet<string> down = new HashSet<string>();
    static long said;
    public static bool On;

    public static void Load(string dir) {
        string p = Path.Combine(dir, "buttons.cfg");
        if (!System.IO.File.Exists(p)) return;
        foreach (string line in System.IO.File.ReadAllLines(p)) {
            var kv = line.Split('#')[0].Split('=');
            if (kv.Length == 2) cfg[kv[0].Trim()] = kv[1].Trim();
        }
        string on;
        On = cfg.TryGetValue("remote_buttons", out on) && on == "on";
        if (!On) return;
        foreach (string n in Names) {
            string w; int num;
            if (!cfg.TryGetValue(n, out w)) continue;
            if (!int.TryParse(w, out num)) num = PadRuntime.FindSwitch(w);
            if (num >= 0) sw[n] = num;
        }
        Loader.Log("remote buttons: on, " + (sw.Count > 0 ? Have() : "no button found") + ", no door switch");
    }

    static string Have() { return string.Join(" ", Names.Where(n => sw.ContainsKey(n)).ToArray()); }

    static string[] Wanted(long now) {
        string[] none = new string[0];
        if (!System.IO.File.Exists(Ctl)) return none;
        string text;
        try { text = System.IO.File.ReadAllText(Ctl); } catch (Exception) { return none; }
        var w = text.Split('\n')[0].Split(new[] { ' ' }, StringSplitOptions.RemoveEmptyEntries);
        long until;
        if (w.Length < 3 || w[1] != "sure" || !long.TryParse(w[0], out until) || until <= now || until - now > MaxCs) return none;
        return w;
    }

    public static void Tick() {
        double up;
        if (!double.TryParse(System.IO.File.ReadAllText("/proc/uptime").Split(' ')[0], System.Globalization.NumberStyles.Float,
                             System.Globalization.CultureInfo.InvariantCulture, out up)) return;
        long now = (long)(up * 100);
        if (now - said >= 100 || now < said) {
            said = now;
            System.IO.File.WriteAllText(State, "pad1 " + now + " none " + Have() + "\n");
        }
        var want = Wanted(now);
        foreach (var kv in sw) {
            bool on = Array.IndexOf(want, kv.Key) >= 1;
            if (on == down.Contains(kv.Key)) continue;
            // one of our own holds only what it pressed; a game still settling the last change is asked again next frame
            if (Glue.SwitchHeld(kv.Value) != on) Glue.SetSwitch(kv.Value, on);
            if (!on && Glue.SwitchHeld(kv.Value)) continue;
            if (on) { down.Add(kv.Key); Loader.Log("remote buttons: " + kv.Key + " pressed"); }
            else down.Remove(kv.Key);
        }
    }
}

public static class PadTime {
    public static float Now { get { return (float)BWatch.Clock(Time.unscaledTime); } }
}

// PAD-2579: for the bot that plays a mode (tools/replay/boardbot.py), in a Try it only (the emulator sets PAD_BLK_DIR):
// what each run did goes in mode.log there, and a file <key>.start or <key>.stop there starts or stops that mode.
static class PadBot {
    internal static readonly string Dir = Set(Environment.GetEnvironmentVariable("PAD_BLK_DIR"));
    static float at = -1f;
    static int was = -1;
    static string Set(string d) { return string.IsNullOrEmpty(d) ? null : d; }

    static void Write(string title, string text) {
        try {
            System.IO.File.AppendAllText(System.IO.Path.Combine(Dir, "mode.log"),
                                         (long)(PadTime.Now * 1000.0) + " [" + title + "] " + text + "\n");
        } catch (Exception) { }
    }

    internal static void Log(CMode m, string text) {
        if (Dir == null || m.Blk == null || string.IsNullOrEmpty(m.Blk.WKey)) return;
        Write(m.Blk.WKey, text);
    }

    static bool Asked(CMode m, string what) {
        string p = System.IO.Path.Combine(Dir, m.Blk.WKey + "." + what);
        if (!System.IO.File.Exists(p)) return false;
        System.IO.File.Delete(p);
        return true;
    }

    internal static void Tick(PadRuntime c) {
        if (at >= 0f && PadTime.Now >= at && PadTime.Now - at < 0.1f) return;
        at = PadTime.Now;
        int on = PadRuntime.Attract ? 0 : 1;
        if (on != was) { Write("mode", "game: in_game " + (was > 0 ? 1 : 0) + " -> " + on); was = on; }
        foreach (var m in c.All) {
            if (m.Blk == null || string.IsNullOrEmpty(m.Blk.WKey)) continue;
            if (Asked(m, "stop") && m.Running) c.Stop(m, "trigger file");
            if (!Asked(m, "start")) continue;
            string own = PadHold.Waits(m), no = null;
            if (m.Running) no = "it is running";
            else if (!c.Playing()) no = "no ball is in play";
            else if (own != null) no = "the game's " + own + " is running";
            else foreach (var x in c.All) if (x.Running) { no = (x.Blk != null && !string.IsNullOrEmpty(x.Blk.WKey) ? x.Blk.WKey : x.Name) + " is running"; break; }
            if (no != null) Log(m, "not started: " + no);
            else c.StartMode(m);
        }
    }
}

public static class Loader {
    public const string Version = "2";
    public static readonly string LogPath =
        Environment.GetEnvironmentVariable("PADUNITY_LOG") ?? "/game/logs/padunity.log";
    static readonly object gate = new object();
    static bool started, ported;
    static int frames;
    public static PadRuntime Runtime;

    public static void Log(string s) {
        try {
            lock (gate)
                File.AppendAllText(LogPath, DateTime.Now.ToString("HH:mm:ss.fff") + " [managed] " + s + "\n");
        } catch (Exception) { }
        var t = Trace.On;
        if (t != null) try { t.ModeLine(s); } catch (Exception) { }
    }

    public static void Init() {
        Log("loaded: PadModes runtime " + Version + " (" + Glue.Framework + ") in domain \"" +
            AppDomain.CurrentDomain.FriendlyName + "\", CLR " + Environment.Version + ", from " +
            typeof(Loader).Assembly.Location);
        // Nothing of the game's may be touched on this thread: the first access to a game
        // class runs its static constructor here, and Scooby-Doo's Machine then deadlocked
        // against the main thread (PAD-1387).  Only the event subscription happens here.
        Application.onBeforeRender += OnFrame;
    }

    // Main thread, once per frame.
    static void OnFrame() {
        try {
            frames++;
            if (!started) {
                if (!Glue.Ready()) return;
                started = true;
                Runtime = new PadRuntime();
                Runtime.Load();
            }
            if (Glue.Ensure(Runtime))
                Log("PadRuntime added as game mode " + PadRuntime.ModeId + " (" + Glue.Framework + ") after " +
                    frames + " frames; the game now has " + Glue.ModeCount() + " modes");
            if (!ported) { ported = true; Port.WriteIfAsked(); }
            Glue.Poll(Runtime);
            Runtime.Frame();
            try { PadLights.Frame(); } catch (Exception e) { Log("light shows: " + e); }   // PAD-2139
        } catch (Exception e) { Log("frame: " + e); }
    }
}

// One custom mode: its keys and where it is.
public class CMode : IBMode {
    public string File, Name, Title;
    public Dictionary<string, string> K = new Dictionary<string, string>();
    public List<int> Start = new List<int>(), Shots = new List<int>(), Combo = new List<int>();
    public int StartCount = 1, Complete, Seconds = 20, ComboSeconds = 5;
    public long Points = 1000000, CompletePoints, StartScore;
    // start rules (PAD-1424): start_on events, start_after game modes, once a ball/game, reset
    public HashSet<string> StartOn = new HashSet<string>(), StartAfter = new HashSet<string>();
    public string Once = "no";
    public bool ResetEachBall;
    // start_hold = yes (PAD-1623): a challenge of its own on the game's START BUTTON HOLD setting
    // (Ultraman, Halloween): never in a normal game; holding Start plays one ball of just this mode
    public bool Challenge;
    // state
    public int Hits, Made, ComboAt;
    public long Total;
    public bool Running, RanThisBall, RanThisGame;
    public HashSet<string> InPlace = new HashSet<string>();   // in_place_of (PAD-2042): the game's modes it starts in place of
    public float EndsAt, ComboTime;
    public HashSet<int> ScoreFired = new HashSet<int>();
    public bool MbLast, MbTold;                  // PAD-2367: multiball_until = last_ball, and said so this run
    public List<string> AllOf = new List<string>();              // PAD-2367: start_all, how many of them, and per side the ones played
    public int AllNeed, BoardSecs = 5;
    public bool AllWait;                         // PAD-2487: they are played, and one of the game's own modes still runs
    public string GameModes = "hold";            // PAD-2487, PadHold.cs: game_modes, hold_multiballs, allow_game_modes
    public bool HoldMultiballs = true;
    public HashSet<string> AllowModes = new HashSet<string>(), HeldTold = new HashSet<string>();
    public Dictionary<int, List<string>> AllGot = new Dictionary<int, List<string>>();
    public List<BoardPic> Board = new List<BoardPic>();          // the progress board: its pictures, the lit mode, until when
    public string BoardLit = "";
    public float BoardUntil;
    public Dictionary<string, ModeSetting> Settings = new Dictionary<string, ModeSetting>();
    // PAD-2367, PadMix.cs: what the file asks (..0) and what holds now (its blocks may change it): the game's channels heard
    // (null = all) and the share of the music kept under a callout (-1 = the game's own dip)
    public HashSet<string> Heard0, Heard;
    public float Duck0 = -1f, Duck = -1f;
    public bool HoldBall, Launch, NoLaunch;
    public string Pending;                       // PAD-2367: an earned start waiting for a ball on start_at, and whose
    public int PendingSide;
    // lamps, coils, balls (PAD-1424)
    public List<string> Lamps = new List<string>();
    public Color32 LampColor = new Color32(255, 255, 255, 255);
    public int LampBlink = 4, MbBalls, MbSave = 10, AddTimes = 1, BallSave, Added;
    public List<int> MbOn = new List<int>(), StartAt = new List<int>(), AddBall = new List<int>(), HoldOn = new List<int>();
    public string HoldWhen = "shots", HoldCoil;
    public int HoldMs = 1000, HoldPower = 8;
    public bool HoldsOk, MbServed, MbSeen, Held;
    public int RunPlayer;                       // PAD-2293: who was up when it started
    public float StartedAt, MbAt, OneSince, HeldUntil;
    // PAD-2493: what ends it (ends_on), the list it is picked from (starts_on = select), its scoring shots' lamps
    public string EndsOn = "drain", EndEvent, SelectTitle = "";
    public bool Select, Carried;                 // Carried: its ball is over and its clock runs on
    public List<int> SelectButtons = new List<int>(), SelectHold = new List<int>();
    public List<LampGroup> Groups = new List<LampGroup>();
    // a mode's own files (PAD-1424)
    public bool MusicOn;
    public List<GameObject> Media = new List<GameObject>();
    // PAD-2492: sound_by_mode, music mode -> which sound -> its file or callout; those of the music mode it started in
    public Dictionary<int, Dictionary<string, string>> ByMode = new Dictionary<int, Dictionary<string, string>>();
    public Dictionary<string, string> ByNow;
    public string MusicPlain = "";
    public VideoFiles Video;                 // PAD-1675: video_mode = <slug> (PadVideo.cs)
    // Spike 2's rules (PAD-1508; tools/jjp_emu/MODES.md "Spike 2's rules")
    public List<KeyValuePair<List<int>, long>> ShotPoints = new List<KeyValuePair<List<int>, long>>();
    public bool Rising, NeedsBall;
    public List<int> EndShots = new List<int>();
    public int StartMax, Cooldown, RunsGame, ShotEvery;
    public float EndedAt;
    public List<Also> StartAlso = new List<Also>();
    public string Needs = "", Pattern = "", Inside = "";
    public CMode NeedsMode, InsideMode;      // start_needs; inside: the mode of ours it runs inside
    public List<At> SoundAt = new List<At>();
    // PAD-2130: the values as written (each start scales them for the player up), and use_handicap = no
    public int Seconds0, Complete0, BallSave0, MbSave0;
    public bool HcOff;
    // PAD-2137: its online lines (Coop.Online), and in a teams game the other team's progress, kept while it is not up
    public List<Onl> Online = new List<Onl>();
    public Dictionary<int, SideState> Sides = new Dictionary<int, SideState>();

    public string Get(string k, string dflt) {
        string v;
        return K.TryGetValue(k, out v) && v.Length > 0 ? v : dflt;
    }

    // PAD-2039: a mode made of blocks (PadBlocks.cs): its program, and the title and music a run starts with
    public BProgram Blk;
    public string Title0 = "", Music0 = "";
    public BProgram Blocks { get { return Blk; } }
    public string BName { get { return Name; } }
    public string BFile { get { return File; } }
    public bool BRunning { get { return Running; } }
    public int BSeconds { get { return Seconds; } }
    public double BLeft { get { return EndsAt > 0 ? Math.Max(0.0, EndsAt - PadTime.Now) : 0.0; } }
    public void BSetLeft(double secs) { EndsAt = PadTime.Now + (float)Math.Max(0.0, secs); }
    public long BMade { get { return Made; } }
    public long BTotal { get { return Total; } set { Total = value; } }
    public string BTitle { get { return Title; } set { Title = value; } }
}

// Lamps of a mode's with one colour and pattern: its lamps line's, and its scoring shots' (PAD-2493)
public class LampGroup {
    public List<string> Names;
    public Color32 Color;
    public string Hex, Pattern;
    public int Blink, Phase = -1;
    public float At;
}

// start_also: one line's switches, the hits it wants and has (PAD-1508)
public class Also { public List<int> Sw; public int Count = 1, Got; }
// sound_at: a sound at N seconds left, once a run (PAD-1508)
public class At { public int Secs; public string Sound; public bool Done; }
// PAD-2137: an online line (when 0 start, 1 shot, 2 won, 3 end; Sw the switch a shot line names, else -1)
public class Onl { public int When, Sw = -1; public string Count; public long N; }
// PAD-2137: a team's progress toward a mode's start, kept while the other team plays (Coop.BallStart)
public class SideState { public int Hits, RunsGame; public bool RanThisGame; public int[] Also; public float EndedAt; }

public class PadRuntime {
    // keys a mode file may give on several lines (PAD-1508), newline-joined as the check reads them
    static readonly Dictionary<string, int> Repeatable = new Dictionary<string, int> {
        { "practice_game", 64 },                     // PAD-2747
        { "shot_points", 8 }, { "start_also", 3 }, { "sound_at", 8 }, { "attract_item", 16 }, { "online", 8 }, { "practice_row", 128 },
        { "progress", 32 }, { "setting", 16 }, { "sound_by_mode", 16 } };   // online: PAD-2137; the last: PAD-2492
    public const int ModeId = 9001;
    internal Wizard Wiz;                         // PAD-2367
    public string Dir;
    public List<CMode> All = new List<CMode>();
    public Dictionary<string, string> Title = new Dictionary<string, string>();
    public static Dictionary<string, string> TitleKeys = new Dictionary<string, string>();
    public long Scale = 1;
    // the start-hold challenge this game is (PAD-1623): the glue sets it at the game's first ball,
    // null in a normal game
    public CMode Challenge;
    bool traceLamps;          // PAD-1508 proof runs: what a lamp_pattern puts, in the log
    bool ballLive;
    float ballAt;
    CMode shown;
    Panel panel;
    // our callouts in the game's queue, by clip name, until its voice channel takes them
    readonly List<string> queued = new List<string>();
    // what Track() saw last (the titles that do not announce a game or a ball)
    bool tActive, tTilted;
    int tPlayer = -1, tBall = -1;

    // ------------------------------------------------------------------ the mode folder
    public void Load() {
        Dir = Environment.GetEnvironmentVariable("PADMODES_DIR");
        if (string.IsNullOrEmpty(Dir))
            Dir = Path.Combine(Path.GetDirectoryName(typeof(Loader).Assembly.Location) ?? ".", "modes");
        PadButtons.Load(Dir);      // PAD-2373: the remote buttons, modes or none
        Feed.Make(Dir);            // PAD-2101: the score feed, modes or none
        PadChat.Make();                  // PAD-2580: chat's vote, asked at the same address
        PadRoom.Make(Dir);         // PAD-2529: the room lights, with a feed or without
        Boards.KeepIn = PadLevels.Folder(Dir);                       // PAD-2629
        Boards.MenuOpen = () => Practice.IsOpen;
        Boards.Make(Dir);          // PAD-2293: the mode boards, with a feed or without
        Photos.Make();             // PAD-2466: the champions' photos, with a feed
        if (!Directory.Exists(Dir)) { Loader.Log("no mode folder " + Dir + ": no custom modes"); return; }
        if (System.IO.File.Exists(Path.Combine(Dir, "off"))) { Loader.Log(Dir + "/off is there: custom modes are off"); return; }
        PadStock.Load(Dir);             // PAD-2368: the game's own modes, changed (PadStock.cs)
        PadLights.Load(Dir);            // PAD-2139: the light shows (PadLights.cs), modes or none
        string tp = Path.Combine(Dir, "title.cfg");
        if (System.IO.File.Exists(tp))
            foreach (var kv in Parse(System.IO.File.ReadAllText(tp))) Title[kv.Key] = kv.Value;
        long.TryParse(Get(Title, "points_scale", "1"), out Scale);
        TitleKeys = Title;                    // PAD-2137: co-op's banner in title.cfg's fonts
        Trace.Make(Dir, Title, Loader.LogPath);
        PadLevels.Load(Title, Dir);           // PAD-2130: title.cfg's handicap and difficulty, then the operator's saved ones
        traceLamps = System.IO.File.Exists(Path.Combine(Dir, "trace_lamps"));
        placeTrace = System.IO.File.Exists(Path.Combine(Dir, "trace_place"));   // PAD-2042 proofs: every start the game makes
        if (Scale < 1) Scale = 1;
        foreach (var f in Directory.GetFiles(Dir, "*.mode").OrderBy(x => x, StringComparer.Ordinal)) {
            var m = new CMode { File = Path.GetFileName(f) };
            foreach (var kv in Title) m.K[kv.Key] = kv.Value;
            foreach (var kv in Parse(System.IO.File.ReadAllText(f))) {
                string had;
                if (Repeatable.ContainsKey(kv.Key) && Title.TryGetValue(kv.Key, out had) && had.Length > 0)
                    m.K[kv.Key] = had + "\n" + kv.Value;     // title.cfg's lines and the mode's add up
                else m.K[kv.Key] = kv.Value;
            }
            m.Name = m.Get("name", m.File.Substring(0, m.File.Length - 5));
            m.Title = m.Get("title", m.Name);
            m.Start = SwitchList(m, "start");
            m.Shots = SwitchList(m, "shots");
            m.StartCount = Math.Max(1, Int(m.Get("start_count", "1")));
            m.Points = Long(m.Get("points", "1000000"));
            m.Seconds = Int(m.Get("seconds", "20"));
            m.Complete = Int(m.Get("complete", "0"));
            m.CompletePoints = Long(m.Get("complete_points", "0"));
            m.Combo = SwitchList(m, "start_combo");
            m.ComboSeconds = Math.Max(0, Int(m.Get("combo_seconds", "5")));     // 0: no time limit (PAD-1508)
            m.StartScore = Long(m.Get("start_score", "0"));
            foreach (var w in Words(m.Get("start_on", ""))) m.StartOn.Add(w.ToLowerInvariant());
            foreach (var w in Words(m.Get("start_after", ""))) m.StartAfter.Add(w.ToLowerInvariant());
            m.Once = m.Get("start_once", "no");
            m.ResetEachBall = m.Get("start_count_reset", "game") == "ball";
            m.Challenge = m.Get("start_hold", "no").ToLowerInvariant() == "yes";
            LampsCoilsBalls(m);
            Spike2Rules(m);
            Mix.Read(m);                          // PAD-2367
            // PAD-2130: the values as written; each start scales them for the player up
            m.Seconds0 = m.Seconds; m.Complete0 = m.Complete; m.BallSave0 = m.BallSave; m.MbSave0 = m.MbSave;
            m.HcOff = m.Get("use_handicap", "yes").Trim().ToLowerInvariant() == "no";
            Coop.ReadOnline(m);                                   // PAD-2137: online co-op counts
            if (m.Get("video_mode", "").Length > 0) {            // PAD-1675: a video mode (PadVideo.cs)
                Loader.Log(PadVideo.Prepare(this, m));
                m.Cooldown = Math.Max(m.Cooldown, 5);              // the ball is still on its start switch when it ends
            }
            m.Title0 = m.Title; m.Music0 = m.MusicPlain = m.Get("music", "");
            string blk = Path.Combine(Dir, m.File.Substring(0, m.File.Length - 5) + ".blk");
            if (System.IO.File.Exists(blk)) {                    // PAD-2039: a mode made of blocks (PadBlocks.cs)
                try {
                    m.Blk = new BProgram(System.IO.File.ReadAllText(blk), m.Name);
                    Loader.Log(m.File + ": blocks, " + m.Blk.Scripts.Count + " script(s), " + m.Blk.Kept.Count +
                        " variable(s), " + m.Blk.NTimers + " timer(s), " + m.Blk.Files.Count + " file(s)");
                } catch (Exception e) {
                    Loader.Log(m.File + ": FAIL - its blocks " + Path.GetFileName(blk) + " cannot be read: " + e.Message);
                }
            }
            string code = m.Get("code", "").Trim();
            if (code.Length > 0 && m.Blk == null) {              // PAD-2495: a mode with code of its own (PadCode.cs)
                try {
                    var run = new CodeRun(Path.Combine(Dir, Path.GetFileName(code) + ".dll"), m.Name, Loader.Log);
                    m.Blk = run.Program();
                    Loader.Log(m.File + ": code " + run.File + ": " +
                        (run.Has.Count > 0 ? string.Join(" ", run.Has.ToArray()) : "no function this runtime calls"));
                } catch (Exception e) {
                    Loader.Log(m.File + ": FAIL - its code " + code + ".cs cannot be read: " + e.Message + "; the mode plays by its form");
                }
            }
            All.Add(m);
            if (m.StartOn.Count + m.StartAfter.Count + m.Combo.Count > 0 || m.StartScore > 0)
                Loader.Log("mode " + m.File + " start rules: on " + string.Join(" ", m.StartOn.ToArray()) +
                    "; after " + string.Join(" ", m.StartAfter.ToArray()) + "; score " + m.StartScore +
                    "; combo " + Names(m.Combo) + " within " + m.ComboSeconds + " s; once " + m.Once +
                    "; count reset " + (m.ResetEachBall ? "ball" : "game"));
            Loader.Log("mode " + m.File + " \"" + m.Name + "\": start " + Names(m.Start) + " x" + m.StartCount +
                ", shots " + Names(m.Shots) + " " + m.Points + " each, " + m.Seconds + " s, complete " + m.Complete +
                " (+" + m.CompletePoints + ")");
        }
        foreach (var m in All) {
            if (m.Inside.Length == 0) continue;
            m.InsideMode = All.FirstOrDefault(x => x != m && string.Equals(x.Name, m.Inside, StringComparison.OrdinalIgnoreCase));
            Loader.Log(m.File + (m.InsideMode == null ? ": inside " + m.Inside + ": no other mode of ours has that name; it can never start"
                                                      : ": runs inside " + m.InsideMode.Name + " (starts only while it runs, ends with it)"));
        }
        foreach (var m in All) {
            if (m.Needs.Length == 0) continue;
            m.NeedsMode = All.FirstOrDefault(x => x != m && string.Equals(x.Name, m.Needs, StringComparison.OrdinalIgnoreCase));
            if (m.NeedsMode == null) Loader.Log(m.File + ": start_needs " + m.Needs + ": no other mode of ours has that name; it can never start");
        }
        Loader.Log(All.Count + " custom mode(s) from " + Dir + "; points scale " + Scale);
        bhost = new BlocksHost(this);
        Blocks = new BPlayer(bhost, All.Cast<IBMode>());
        Coop.Ready();                                // PAD-2137: co-op's records
        if (Cards.Chars.Count > 0) {                 // PAD-2496
            charButtons = Words(Get(Title, "character_buttons", "")).Select(w => FindSwitch(w)).Where(n => n >= 0).ToList();
            if (charButtons.Count != 3) Loader.Log("characters: this game's buttons for the list are not known; nobody picks one");
        }
        Wiz = new Wizard(this);                      // PAD-2367: start_all and its board
        ModeSetting.Load(All, Title, Dir);           // PAD-2367: the modes' own rows, before anything saves the page
        try { Types.Load(this, Title, Dir); } catch (Exception e) { Loader.Log("game types: FAIL - " + e); }        // PAD-2367
        PadLevels.Saved(Title, Dir, All.Any(m => m.Blk != null && m.Blk.SKey.Count > 0));   // PAD-2133
        PadLevels.CompBoot();                        // PAD-2131: a power on: the row Off
        Blocks.Store = PadLevels.Store;
        Blocks.PlayerUp = () => Glue.HasPlayers() ? Glue.Player() + 1 : 0;
        if (Types.Any || Types.Tables || PadLevels.IpOn || PadLevels.CpOn || PadLevels.HcOn || PadLevels.DfOn || PadLevels.CoOn || PadLevels.SvOn || PadLevels.PrOn || PadQuiet.On || PadCaptions.On || PadSounds.Rowed || PadThemes.Rowed || PadAccess.Any || ModeSetting.All.Count > 0) {      // PAD-2130, PAD-2131, PAD-2132, PAD-2164, PAD-2138: the operator's page, in attract
            try { PadPage.Ready(Title); } catch (Exception e) { Loader.Log("settings page: FAIL - " + e); }
        }
        try { PadAttract.Ready(Title, Dir); } catch (Exception e) { Loader.Log("attract items: FAIL - " + e); }   // PAD-2136
        try { PadSounds.Ready(this); } catch (Exception e) { Loader.Log("sounds: FAIL - " + e); }                 // PAD-2134
        try { PadAccess.Ready(); } catch (Exception e) { Loader.Log("accessibility: FAIL - " + e); }              // PAD-2138
        placed = PlaceWanted();
        if (placed) {                    // PAD-2042: a mode takes the place of one of the game's own
            try { Loader.Log("in the place of the game's modes: " + Glue.Place(this)); }
            catch (Exception e) { Loader.Log("in the place of the game's modes cannot work: " + e.Message); }
        }
        try { PadHold.Load(this, Title); } catch (Exception e) { Loader.Log("the game's own modes: FAIL - " + e); }   // PAD-2487
    }

    // ------------------------------------------------------------------ PAD-2039: modes made of blocks
    public BPlayer Blocks;
    BlocksHost bhost;
    bool placed;                     // the game's mode starts come by us first
    bool HasBlocks { get { return Blocks != null && Blocks.Modes.Count > 0; } }

    // What a mode made of blocks asks of the game, as the P-ROC runtime's host does it (padblocks_proc.py).
    class BlocksHost : IBlocksHost {
        readonly PadRuntime r;
        class HeldCoil { public CMode M; public string Coil; public float Until; }
        readonly List<HeldCoil> held = new List<HeldCoil>();
        readonly Dictionary<string, int> lit = new Dictionary<string, int>();
        float litAt;

        public BlocksHost(PadRuntime r) { this.r = r; }
        public double Now() { return PadTime.Now; }
        public void Log(string s) { Loader.Log(s); }
        HashSet<string> lamps;
        public bool HasLamp(string name) {                       // PAD-2495
            if (lamps == null || lamps.Count == 0) lamps = new HashSet<string>(Glue.Lamps().Select(l => PadRuntime.Tok(l)));
            return lamps.Contains(PadRuntime.Tok(name));
        }
        public bool Playing() { return r.Playing(); }
        public bool InGame() { return r.Playing(); }
        public string Take(IBMode m, BProgram b) {       // PAD-2746
            if (b != null) ((CMode)m).Blk = b;
            return r.placed ? "" : "it takes the place of one of the game's own modes now";
        }
        public bool CanStart(IBMode m) { return r.Playing() && r.Blocked((CMode)m) == null; }
        public void Start(IBMode m, string why) { Loader.Log(m.BName + ": started by " + why); r.Earned((CMode)m, why); }
        public void Stop(IBMode m, string why) { r.Stop((CMode)m, why); }
        public long Award(long points) { return r.Score(points); }
        public int Balls() { return Glue.BallsInPlay(); }
        public int Player() { return Glue.Player() + 1; }

        public void Multiball(IBMode bm, int balls, int save) {
            var m = (CMode)bm;
            int have = Math.Max(1, Glue.BallsInPlay());
            string got = balls > have ? ": " + Glue.AddBalls(balls - have) : "";
            Loader.Log(m.Name + ": multiball, " + balls + " balls asked for (" + have + " in play), ball save " + save + " s" + got);
            if (save > 0) r.Save(m, save, Math.Max(2, balls));
        }

        public void BallSave(IBMode m, int secs) { r.Save((CMode)m, secs, 1); }
        public double BallSaveLeft() { return Glue.BallSaveLeft(); }      // PAD-2743
        public void BallSaveSet(double secs) { Glue.BallSaveSet(secs); }
        public void BallSaveHand() { Mix.SaveHand(); }
        public void GameSound(IBMode m, string name) { r.Sound((CMode)m, "blocks", name); }
        public void FileSound(IBMode m, string name) { Files.PlaySound(r, (CMode)m, "blocks", name); }

        public void Music(IBMode bm, string name) {
            var m = (CMode)bm;
            if (m.MusicOn) Files.Music(r, m, false);
            m.K["music"] = name ?? m.Music0;
            if (m.Get("music", "").Length > 0) Files.Music(r, m, true);
        }

        public int SwitchOn(string name) {            // PAD-2691
            int n = FindSwitch(name);
            if (n < 0) return -1;
            try { return Glue.SwitchHeld(n) ? 1 : 0; } catch (Exception) { return -1; }
        }
        public void Coil(IBMode bm, string name, int ms) {
            var m = (CMode)bm;
            if (ms > 0) {                         // the checks let only the port's hold-safe coils be held
                ms = Math.Max(100, Math.Min(5000, ms));
                string how = Glue.CoilHold(name, 8);
                if (how == null) { Loader.Log(m.Name + ": coil " + name + " is not one of this game's coils"); return; }
                held.Add(new HeldCoil { M = m, Coil = name, Until = PadTime.Now + ms / 1000f });
                Loader.Log(m.Name + ": coil " + name + " held " + ms + " ms (" + how + ")");
                return;
            }
            string p = Glue.CoilPulse(name, 0);
            Loader.Log(m.Name + ": coil " + name + (p == null ? " is not one of this game's coils" : " pulsed (" + p + ")"));
        }

        // a held coil's time up, or its mode's end: let go
        public void Release(CMode m) {
            foreach (var h in held.Where(x => m == null ? x.Until <= PadTime.Now : x.M == m).ToList()) {
                held.Remove(h);
                Glue.CoilRelease(h.Coil);
                Loader.Log(h.M.Name + ": let go of " + h.Coil);
            }
        }

        // our colour on a lamp (the game's lightshows clear the layer: set again four times a second), or handed back
        public void Paint(string lamp, int rgb) {
            if (rgb < 0) { lit.Remove(lamp); Glue.LampRelease(lamp); return; }
            lit[lamp] = rgb;
            PadAccess.Light(lamp, Rgb(rgb));       // PAD-2138
        }

        static Color32 Rgb(int v) { return new Color32((byte)(v >> 16), (byte)(v >> 8), (byte)v, 255); }

        public void Tick() {
            Release(null);
            float now = PadTime.Now;
            OverTick(now);                       // PAD-2369
            if (now - litAt < 0.25f) return;
            litAt = now;
            foreach (var kv in lit) PadAccess.Light(kv.Key, Rgb(kv.Value));   // PAD-2138
        }

        public ICollection<string> GameModes() { return new HashSet<string>(Glue.RunningModes()); }
        public long Setting(IBMode m, string key) {      // PAD-2367
            ModeSetting s;
            return key != null && ((CMode)m).Settings.TryGetValue(key, out s) ? s.Read() : 0;
        }
        public void Hold(IBMode m, bool on) { Mix.BHold(r, (CMode)m, on); }
        public void Heard(IBMode m, bool on) { Mix.BHeard((CMode)m, on); }
        public void Duck(IBMode m, int keep) { Mix.BDuck((CMode)m, keep); }
        public long AllPlayed(IBMode m) { return Wizard.Got((CMode)m).Count; }
        public void Redraw() { r.Draw(); }

        // ---- PAD-2369: online counts, the flippers, a menu's ball hold, clips and the game's own light shows
        public void OnlineAdd(IBMode m, string count, long n) {
            long now;
            if (Feed.On != null && Feed.On.Count(count, (int)Math.Min(int.MaxValue, n), out now))
                Loader.Log("\"" + m.BName + "\": online blocks: " + count + " +" + n + " (now " + now + ")");
        }

        bool flips, videoWas;                    // the flippers are off for the blocks; a video mode was on
        float keepAt;
        // A video mode takes the flippers itself, and gives them back as it found them; at a ball's end they are the game's.
        public void FlippersYield(bool ballEnds) {
            if (!flips) return;
            flips = false;
            if (!ballEnds) Glue.FlippersOn();
        }
        public void Flippers() {
            bool want = r.Blocks != null && r.Blocks.FlippersOff() && r.Playing() && !PadVideo.Any();
            if (want == flips) return;
            flips = want;
            if (want) Glue.FlippersOff();
            else if (r.Playing() && !PadVideo.Any() && Practice.Draining == null) Glue.FlippersOn();
            Loader.Log("blocks: the flippers are " + (want ? "off" : "on"));
        }

        public bool VideoPlaying() { return PadVideo.Any(); }

        CMode menuHolds;
        public void MenuHold(IBMode m, bool on) {
            if (on) { if (!Mix.Holding) { Mix.Hold(r, (CMode)m); if (Mix.Holding) menuHolds = (CMode)m; } }
            else if (menuHolds != null) { menuHolds = null; Mix.LetGo("the menu closed"); }
        }

        bool clipOver;
        public void Clip(IBMode m, string file, bool loop) {
            clipOver = false;
            Files.ClipOver(r, (CMode)m, file, loop, () => clipOver = true);
        }

        class RunShow { public Func<bool> On; public Action Over; }
        readonly List<RunShow> shows = new List<RunShow>();
        public Action GameShow(IBMode m, string name, Action over) {
            Action stop;
            var on = Glue.ShowPlay(name, out stop);
            if (!on()) throw new Exception("the game did not play it");
            var s = new RunShow { On = on, Over = over };
            shows.Add(s);
            return () => { shows.Remove(s); if (s.On()) stop(); };
        }

        readonly BlocksOver screen = new BlocksOver();
        void OverTick(float now) {
            foreach (var s in shows.Where(x => !x.On()).ToList()) { shows.Remove(s); s.Over(); }
            if (clipOver) { clipOver = false; r.Blocks.ClipOver(); }
            bool v = PadVideo.Any();
            if (videoWas && !v) Flippers();
            videoWas = v;
            if (flips && now >= keepAt) { keepAt = now + 1f; Glue.FlippersKeepOff(); }
            screen.Tick(r.Blocks);
        }
    }

    // PAD-2369: an open menu's buttons, asked before anything else sees them; true: the game must not see this one.  A
    // held menu keeps all three from the game, one that holds nothing only its Action button (the flippers still flip).
    // Scooby-Doo's and Evil Dead's frameworks tell their modes about a switch and take no answer: there the game hears
    // the button too, and OnSwitch keeps it from our own shots and starts.
    readonly HashSet<int> menuHid = new HashSet<int>();
    int menuAte = -1;
    public bool MenuHides(int sw, bool down) {
        if (Blocks == null) return false;        // PAD-2493: the mode list is there with no mode made of blocks
        if (!down) return menuHid.Remove(sw);
        string n = Glue.SwitchName(sw);
        if (PadVideo.Any() || !Blocks.MenuTakes(n)) return false;
        try { IdlePause.Saw(sw); } catch (Exception e) { Loader.Log("idle_pause: " + e); }
        if (Blocks.MenuDown(n)) { menuHid.Add(sw); return true; }
        menuAte = sw;
        return false;
    }
    bool MenuAte(int sw) {
        if (menuAte != sw && !MenuHides(sw, true) && menuAte != sw) return false;
        menuAte = -1;
        menuHid.Remove(sw);
        return true;
    }
    public void VideoTakesFlippers() { if (bhost != null) bhost.FlippersYield(false); }

    static readonly string[] ByModeKeys = { "sound_start", "sound_shot", "sound_complete", "sound_end", "music" };   // PAD-2492

    // PAD-2492: the sounds and the music of the operator's music mode, as the mode starts
    static void PickByMode(CMode m) {
        if (m.ByMode.Count == 0) return;
        m.ByNow = null;
        if (PadSounds.Rowed) m.ByMode.TryGetValue(PadSounds.Mode, out m.ByNow);
        string mus;
        m.Music0 = m.ByNow != null && m.ByNow.TryGetValue("music", out mus) ? mus : m.MusicPlain;
        m.K["music"] = m.Music0;
        if (m.ByNow != null)
            Loader.Log(m.Name + ": music mode " + PadSounds.Mode + ": " + string.Join(", ", m.ByNow.Select(kv => kv.Key + " " + kv.Value).ToArray()));
    }

    static string[] Lines(CMode m, string key) {
        return m.Get(key, "").Split('\n').Select(x => x.Trim()).Where(x => x.Length > 0).ToArray();
    }

    // PAD-1508: Spike 2's rules, the JJP runtime's keys
    void Spike2Rules(CMode m) {
        foreach (var ln in Lines(m, "shot_points")) {
            var w = ln.Split(new[] { ' ', '\t' }, StringSplitOptions.RemoveEmptyEntries);
            long pts;
            if (w.Length < 2 || !long.TryParse(w[w.Length - 1].Replace(",", "").Replace("_", ""), out pts)) {
                Loader.Log(m.File + ": shot_points " + ln + ": wants <switches> <points>; skipped"); continue;
            }
            m.K["pad_sp"] = string.Join(" ", w.Take(w.Length - 1).ToArray());
            m.ShotPoints.Add(new KeyValuePair<List<int>, long>(SwitchList(m, "pad_sp"), pts));
        }
        m.Rising = m.Get("points_ladder", "fixed") == "rising";
        m.EndShots = SwitchList(m, "end_shots");
        m.StartMax = Math.Max(0, Int(m.Get("start_max", "0")));
        m.Cooldown = Math.Max(0, Int(m.Get("cooldown", "0")));
        foreach (var ln in Lines(m, "start_also")) {
            var w = ln.Split(new[] { ' ', '\t' }, StringSplitOptions.RemoveEmptyEntries).ToList();
            int count = 1, c;
            if (w.Count > 1 && int.TryParse(w[w.Count - 1], out c) && c > 0) { count = Math.Min(99, c); w.RemoveAt(w.Count - 1); }
            m.K["pad_also"] = string.Join(" ", w.ToArray());
            m.StartAlso.Add(new Also { Sw = SwitchList(m, "pad_also"), Count = count });
        }
        if (m.StartAlso.Count > 0 && m.Start.Count == 0) {
            Loader.Log(m.File + ": start_also adds to start, and there is no start line: ignored"); m.StartAlso.Clear();
        }
        var nw = Words(m.Get("start_needs", "")).ToList();
        m.NeedsBall = nw.Count > 0 && nw[nw.Count - 1] == "ball";
        if (nw.Count > 0 && (nw[nw.Count - 1] == "ball" || nw[nw.Count - 1] == "game")) nw.RemoveAt(nw.Count - 1);
        m.Needs = string.Join(" ", nw.ToArray());
        foreach (var ln in Lines(m, "sound_at")) {
            int sp = ln.IndexOfAny(new[] { ' ', '\t' }), secs = sp > 0 ? Int(ln.Substring(0, sp)) : 0;
            if (secs <= 0) { Loader.Log(m.File + ": sound_at " + ln + ": wants <seconds left> <sound>; skipped"); continue; }
            m.SoundAt.Add(new At { Secs = secs, Sound = ln.Substring(sp + 1).Trim() });
        }
        foreach (var ln in Lines(m, "sound_by_mode")) {      // PAD-2492
            var w = ln.Split(new[] { ' ', '\t' }, 3, StringSplitOptions.RemoveEmptyEntries);
            int n = w.Length > 0 ? Int(w[0]) : 0;
            if (w.Length < 3 || n < 2 || n > 8 || Array.IndexOf(ByModeKeys, w[1]) < 0) {
                Loader.Log(m.File + ": sound_by_mode " + ln + ": not a music mode (2 to 8), a sound and its file; skipped"); continue;
            }
            if (!m.ByMode.ContainsKey(n)) m.ByMode[n] = new Dictionary<string, string>();
            m.ByMode[n][w[1]] = w[2].Trim();
        }
        m.ShotEvery = Math.Max(0, Int(m.Get("sound_shot_every", "0")));
        m.Pattern = m.Get("lamp_pattern", "").ToLowerInvariant();
        m.Inside = m.Get("inside", "").Trim();
        foreach (var part in m.Get("in_place_of", "").Split(',')) {
            if (part.Trim().Length > 0) m.InPlace.Add(PlaceKey(part));
            foreach (var w in Words(part)) m.InPlace.Add(PlaceKey(w));
        }
        if (m.InPlace.Count > 0) Loader.Log(m.File + ": in place of the game's " + m.Get("in_place_of", "").Trim());
        if (m.ShotPoints.Count + m.EndShots.Count + m.StartAlso.Count + m.SoundAt.Count + m.StartMax + m.Cooldown + m.ShotEvery > 0
            || m.Rising || m.Needs.Length > 0 || m.Pattern.Length > 0)
            Loader.Log("mode " + m.File + " Spike 2 rules: " + m.ShotPoints.Count + " shot_points, ladder " + (m.Rising ? "rising" : "fixed") +
                ", end shots " + Names(m.EndShots) + ", start_max " + m.StartMax + ", cooldown " + m.Cooldown + " s, " +
                m.StartAlso.Count + " start_also, start_needs " + (m.Needs.Length > 0 ? m.Needs + (m.NeedsBall ? " (this ball)" : " (this game)") : "-") +
                ", " + m.SoundAt.Count + " sound_at, shot sound every " + m.ShotEvery + ", lamp pattern " + (m.Pattern.Length > 0 ? m.Pattern : "-"));
    }

    static Color32 LampRgb(string hex) {
        var c = Panel.Colour(hex);
        return new Color32((byte)(c.r * 255), (byte)(c.g * 255), (byte)(c.b * 255), 255);
    }

    // PAD-2493: what ends the mode, and the list it is picked from. select_buttons and select_hold are lines PAD writes.
    void EndsAndSelect(CMode m) {
        var w = Words(m.Get("ends_on", "drain").ToLowerInvariant());
        m.EndsOn = w.Length > 0 ? w[0] : "drain";
        m.EndEvent = m.EndsOn == "event" && w.Length > 1 ? w[1] : null;
        m.Select = m.Get("starts_on", "shot").Trim().ToLowerInvariant() == "select";
        m.SelectTitle = m.Get("select_title", "").Trim();
        if (m.SelectTitle.Length > 32) m.SelectTitle = m.SelectTitle.Substring(0, 32);
        m.SelectButtons = SwitchList(m, "select_buttons");
        m.SelectHold = SwitchList(m, "select_hold");
        if (m.Select && m.SelectButtons.Count != 3) {
            m.SelectButtons.Clear();
            Loader.Log("mode " + m.File + ": starts_on = select: no buttons for the list, so its start shot starts it");
        }
    }

    // PAD-2493: the lamps line's lamps, and the scoring shots' (lines PAD writes from light_shots). A lamp in both is the shots'.
    void LampGroups(CMode m) {
        m.Groups.Clear();
        var shots = Words(m.Get("shot_lamps", "")).ToList();
        var taken = new HashSet<string>(shots.Select(Tok));
        var own = m.Lamps.Where(x => !taken.Contains(Tok(x))).ToList();
        if (own.Count > 0)
            m.Groups.Add(new LampGroup { Names = own, Color = m.LampColor, Hex = m.Get("lamp_color", "ffffff"), Blink = m.LampBlink,
                Pattern = m.Pattern.Length > 0 ? m.Pattern : (m.LampBlink > 0 ? "blink" : "solid") });
        if (shots.Count > 0)
            m.Groups.Add(new LampGroup { Names = shots, Color = LampRgb(m.Get("shot_lamp_color", "ffffff")),
                Hex = m.Get("shot_lamp_color", "ffffff").TrimStart('#'), Blink = 4, Pattern = m.Get("shot_lamp_pattern", "blink").ToLowerInvariant() });
    }

    // PAD-1424: the game's lamps on a layer of ours, its coils, its balls (MODES.md "Balls and coils")
    void LampsCoilsBalls(CMode m) {
        EndsAndSelect(m);
        m.Lamps = Words(m.Get("lamps", "")).ToList();
        m.LampColor = LampRgb(m.Get("lamp_color", "ffffff"));
        m.LampBlink = Math.Max(0, Math.Min(10, Int(m.Get("lamp_blink", "4"))));
        var mb = Words(m.Get("multiball", ""));
        m.MbBalls = mb.Length > 0 ? Math.Max(0, Math.Min(6, Int(mb[0]))) : 0;
        m.MbSave = mb.Length > 1 ? Math.Max(0, Math.Min(120, Int(mb[1]))) : 10;
        m.MbOn = SwitchList(m, "multiball_on");
        m.MbLast = m.Get("multiball_until", "").Trim().ToLowerInvariant() == "last_ball";       // PAD-2367
        m.StartAt = SwitchList(m, "start_at");
        var ab = Words(m.Get("add_ball", "")).ToList();
        int t;
        if (ab.Count > 1 && int.TryParse(ab[ab.Count - 1], out t)) { m.AddTimes = Math.Max(1, Math.Min(6, t)); ab.RemoveAt(ab.Count - 1); }
        m.K["add_ball_switches"] = string.Join(" ", ab.ToArray());
        m.AddBall = SwitchList(m, "add_ball_switches");
        m.BallSave = Math.Max(0, Math.Min(120, Int(m.Get("ball_save", "0"))));
        var h = Words(m.Get("coil_hold", ""));
        if (h.Length > 0) {
            m.HoldCoil = h[0];
            m.HoldMs = h.Length > 1 ? Math.Max(100, Math.Min(5000, Int(h[1]))) : 1000;
            m.HoldPower = h.Length > 2 ? Math.Max(1, Math.Min(16, Int(h[2]))) : 8;
        }
        string on = m.Get("coil_hold_on", "shots");
        m.HoldWhen = on == "start" || on == "shots" ? on : "switches";
        if (m.HoldWhen == "switches") m.HoldOn = SwitchList(m, "coil_hold_on");
        m.HoldsOk = m.Get("coil_holds", "off") == "on";
        if (m.Lamps.Count > 0 || m.MbBalls > 0 || m.AddBall.Count > 0 || m.BallSave > 0 || m.HoldCoil != null ||
            m.Get("coil_start", "") + m.Get("coil_shot", "") + m.Get("coil_complete", "") != "")
            Loader.Log("mode " + m.File + ": lamps " + string.Join(" ", m.Lamps.ToArray()) + " #" + m.Get("lamp_color", "ffffff") +
                " x" + m.LampBlink + "/s; multiball " + m.MbBalls + " (save " + m.MbSave + " s, on " + Names(m.MbOn) +
                "); add_ball " + Names(m.AddBall) + " x" + m.AddTimes + "; ball_save " + m.BallSave + "; coils " +
                m.Get("coil_start", "-") + " / " + m.Get("coil_shot", "-") + " / " + m.Get("coil_complete", "-") +
                "; hold " + (m.HoldCoil ?? "-") + " " + m.HoldMs + " ms " + m.HoldPower + "/32 on " + m.HoldWhen);
    }

    internal static Dictionary<string, string> Parse(string text) {
        var d = new Dictionary<string, string>();
        foreach (var raw in text.Split('\n')) {
            var line = raw.Trim();
            if (line.Length == 0 || line[0] == '#' || line[0] == ';') continue;
            int eq = line.IndexOf('=');
            if (eq <= 0) continue;
            string k = line.Substring(0, eq).Trim().ToLowerInvariant(), v = line.Substring(eq + 1).Trim(), had;
            int hash = v.IndexOf(" #");
            if (hash >= 0) v = v.Substring(0, hash).Trim();
            int most;
            if (Repeatable.TryGetValue(k, out most) && d.TryGetValue(k, out had) && had.Length > 0) {
                if (had.Split('\n').Length < most) d[k] = had + "\n" + v;     // a line each (PAD-1508)
            } else d[k] = v;
        }
        return d;
    }

    internal static string Get(Dictionary<string, string> d, string k, string dflt) {
        string v;
        return d.TryGetValue(k, out v) && v.Length > 0 ? v : dflt;
    }

    static int Int(string s) { long v = Long(s); return v > int.MaxValue ? int.MaxValue : (int)v; }
    static long Long(string s) {
        long v;
        return long.TryParse((s ?? "").Replace(",", "").Replace("_", ""), NumberStyles.Integer,
            CultureInfo.InvariantCulture, out v) ? v : 0;
    }

    // a lamp or coil name as a mode file writes it, to match the game's ("REAR MAGNET" = REAR_MAGNET)
    public static string Tok(string n) {
        return string.Join("_", (n ?? "").ToLowerInvariant().Split(new[] { ' ', '_', '\t' }, StringSplitOptions.RemoveEmptyEntries));
    }

    static string[] Words(string s) {
        return (s ?? "").Split(new[] { ' ', ',', '\t' }, StringSplitOptions.RemoveEmptyEntries);
    }

    // switch names -> the game's switch numbers
    List<int> SwitchList(CMode m, string key) {
        var o = new List<int>();
        foreach (var w in Words(m.Get(key, ""))) {
            int n = FindSwitch(w);
            if (n < 0) Loader.Log(m.File + ": " + key + " " + w + " is not one of this game's switches (ignored)");
            else o.Add(n);
        }
        return o;
    }

    // A switch by the game's own symbol ("right_inlane") or by its label ("RIGHT INLANE").
    public static int FindSwitch(string w) {
        foreach (var s in Glue.Switches())
            if (string.Equals(s.Sym, w, StringComparison.OrdinalIgnoreCase) ||
                string.Equals(s.Label, w, StringComparison.OrdinalIgnoreCase)) return s.Num;
        return -1;
    }

    static string Names(List<int> l) {
        return l.Count == 0 ? "-" : string.Join(" ", l.Select(n => Glue.SwitchName(n)).ToArray());
    }

    // ------------------------------------------------------------------ the game's messages
    // PAD-2164: the game is over, though Beetlejuice and Scooby-Doo keep their players in attract
    public static bool GameIsOver;
    // PAD-2367: no game is being played (the menu, the score tables, our initials entry and the page may show)
    public static bool Attract { get { return !Glue.HasPlayers() || GameIsOver; } }

    public void OnNewGame() {
        GameIsOver = false;
        selWant.Clear();
        if (Blocks != null) Blocks.ListClose("a new game");
        if (Trace.On != null) Trace.On.GameStart();
        if (Feed.On != null) Feed.On.GameStart();
        if (PadRoom.On != null) PadRoom.On.Game();         // PAD-2529
        if (Boards.On != null) Boards.On.GameStart();      // PAD-2293
        PadLevels.CompGameStart();               // PAD-2131: Prolonged Competition, latched before co-op
        Coop.GameStart();                        // PAD-2137: Co-op Play as it is now, for this game
        Practice.GameStart(this);                // PAD-2132: a practice game when the menu was on a mode
        foreach (var m in All) {
            Stop(m, null);
            m.Hits = 0; m.ComboAt = 0; m.RanThisGame = false; m.ScoreFired.Clear();
            m.RunsGame = 0; m.EndedAt = 0f; m.Pending = null;
            foreach (var a in m.StartAlso) a.Got = 0;
            m.Sides.Clear();
        }
        Cards.NewGame();                         // PAD-2496
        if (Wiz != null) Wiz.NewGame();          // PAD-2367
        extraSeen = -1;
        PadLevels.SavedCheck("a game start");    // PAD-2133: before the saved values are read
        if (HasBlocks) Blocks.GameStart();
        Loader.Log("new_game_started: start counts reset");
    }

    public void OnBallStart() {
        ballLive = true;
        ballAt = PadTime.Now;
        validSeen = saveDone = false; validAt = 0f;
        mbSince = 0f; mbWas = false;
        lastRunning = null;
        extraSeen = -1;            // a new player's count, not an award
        IdlePause.Release("a new ball");   // PAD-2164: the count starts with the ball
        int ball = Glue.Ball(), of = Glue.BallsPerGame();
        Loader.Log("ball_start (ball " + ball + " of " + of + ", player " + (Glue.Player() + 1) + ")");
        if (Feed.On != null) Feed.On.BallStart(Glue.Player() + 1, ball, Challenge != null ? Challenge.Name : null);
        PadLevels.CompBall(ball);                // PAD-2131: every player's ball n draws alike
        PadAccess.BallStart(Glue.Player(), ball);   // PAD-2138: a new game's scores
        Coop.BallStart(All);                     // PAD-2137: the team up's progress, and the team scores for 4 s
        foreach (var m in All) {
            m.RanThisBall = false; m.ComboAt = 0;
            if (m.ResetEachBall) { m.Hits = 0; foreach (var a in m.StartAlso) a.Got = 0; }
        }
        if (HasBlocks) Blocks.BallStart();
        CarryOn();                               // PAD-2493
        if (placeEarly.Count > 0) PlaceEarly(true);      // PAD-2042
        if (Challenge != null && !Challenge.Running) {
            Loader.Log(Challenge.Name + ": the challenge game's ball - it starts now");
            StartMode(Challenge);
        }
        Practice.BallStart(this);                // PAD-2132: the pick starts, and this ball is the last
        if (Wiz != null) Wiz.BallStart();        // PAD-2367
        GameEvent("ball_start");
        if (ball == 1) GameEvent("first_ball");
        if (ball > 0 && of > 0 && ball >= of && Glue.ExtraBallsLeft() <= 0) GameEvent("last_ball");
    }

    // ------------------------------------------------------------------ start rules (PAD-1424)
    public bool ValidSeen { get { return validSeen; } }
    bool validSeen, mbWas;
    float mbSince, rulesAt;
    HashSet<string> lastRunning;
    int extraSeen = -1;

    // PAD-2042: a game mode's name as in_place_of and the game compare it (case and spaces aside)
    public static string PlaceKey(string s) {
        return string.Join("_", (s ?? "").ToLowerInvariant().Split((char[])null, StringSplitOptions.RemoveEmptyEntries));
    }

    // The game is starting one of its modes (names: its class, its own name).  A mode of ours whose
    // in_place_of names it starts instead; then the blocks' When the game starts one of its modes
    // scripts.  True: the game's start is held off (go starts it later, if a script let it run).
    bool placeTrace;
    public bool PlaceHold(string[] names, Action go) {
        names = names.Where(x => !string.IsNullOrEmpty(x)).ToArray();
        if (names.Length == 0) return false;
        var keys = names.Select(PlaceKey).ToList();
        if (placeTrace) Loader.Log("the game starts its " + string.Join(" / ", names) + (Playing() ? "" : " (no ball in play)"));
        // a game on, its ball about to start (Scooby-Doo and Looney Tunes start their Skillshot a moment before
        // their ball_start): a start something takes the place of waits for the ball, then is looked at
        if (!Playing() && Glue.HasPlayers() && PlaceClaims(names)) {
            if (placeEarly.Count == 0) placeEarlyAt = PadTime.Now;
            placeEarly.Add(new KeyValuePair<string[], Action>(names, go));
            return true;
        }
        foreach (var m in All) {
            if (m.InPlace.Count == 0 || m.Running || !keys.Any(k => m.InPlace.Contains(k))) continue;
            if (!Playing()) return false;
            string no = Blocked(m);
            if (no != null) {
                Loader.Log(m.Name + ": the game's " + names[0] + " started as it always does - ours not started (" + no + ")");
                return false;
            }
            Loader.Log(m.Name + ": the game's " + names[0] + " held off - ours starts in its place");
            Earned(m, "in the place of " + names[0], true);
            return true;
        }
        return Blocks != null && Blocks.Place(names, go);
    }

    List<KeyValuePair<string[], Action>> placeEarly = new List<KeyValuePair<string[], Action>>();
    float placeEarlyAt;

    // The ball started (now = true), or none did in 2 s: the starts held for it go on
    void PlaceEarly(bool now) {
        var l = placeEarly.ToList();
        placeEarly.Clear();
        foreach (var kv in l) {
            try {
                if (now && PlaceHold(kv.Key, kv.Value)) continue;
                if (!now) Loader.Log("the game's " + kv.Key[0] + ": no ball started - it starts as it always does");
                kv.Value();
            } catch (Exception e) { Loader.Log("the game's " + kv.Key[0] + " did not start: " + e.Message); }
        }
    }

    // Whether a mode of ours or a place script looks at the start of the game's mode of these names
    public bool PlaceClaims(string[] names) {
        names = names.Where(x => !string.IsNullOrEmpty(x)).ToArray();
        var keys = names.Select(PlaceKey).ToList();
        return names.Length > 0 && (All.Any(m => m.InPlace.Overlaps(keys)) || (Blocks != null && Blocks.Claims(names)));
    }

    // Whether anything looks at the game's mode starts first (in_place_of, or a place script)
    public bool PlaceWanted() { return All.Any(m => m.InPlace.Count > 0) || (Blocks != null && Blocks.Claims()); }

    // Why m may not start (or count toward a start) now, or null: start_once, and Spike 2's
    // start_max, cooldown and start_needs (PAD-1508).
    internal string Blocked(CMode m) {
        string week = Practice.Game == null ? Boards.Hold(m.Name) : null;      // PAD-2629: another mode has the week; practice is no board run
        if (week != null) return week;
        if (Challenge != null && m != Challenge) return "this is " + Challenge.Name + "'s challenge game: only it plays";
        if (Challenge == null && m.Challenge) return "a start-hold challenge: it plays only in its own game (hold Start)";
        if (m.Once == "ball" && m.RanThisBall) return "already ran this ball (start_once)";
        if (m.Once == "game" && m.RanThisGame) return "already ran this game (start_once)";
        if (m.StartMax > 0 && m.RunsGame >= m.StartMax) return "started " + m.RunsGame + " time(s) this game, its start_max";
        if (m.Cooldown > 0 && m.EndedAt > 0f) {
            float left = m.Cooldown - (PadTime.Now - m.EndedAt);
            if (left > 0f) return "cooling down, " + (int)Math.Ceiling(left) + " s left";
        }
        if (m.Needs.Length > 0) {
            if (m.NeedsMode == null) return "start_needs names no mode of ours";
            if (!(m.NeedsBall ? m.NeedsMode.RanThisBall : m.NeedsMode.RanThisGame))
                return m.NeedsMode.Name + " has not run this " + (m.NeedsBall ? "ball" : "game") + " (start_needs)";
        }
        if (m.Inside.Length > 0) {
            if (m.InsideMode == null) return "inside names no mode of ours";
            if (!m.InsideMode.Running) return "it runs inside " + m.InsideMode.Name + ", which is not running";
        }
        string own = PadHold.Waits(m);           // PAD-2487
        if (own != null) return "the game's " + own + " is running";
        return null;
    }

    // start_also (PAD-1508): a hit of one of its lines' switches counts, in any order
    bool AlsoHit(CMode m, int sw) {
        bool hit = false;
        for (int i = 0; i < m.StartAlso.Count; i++) {
            var a = m.StartAlso[i];
            if (!a.Sw.Contains(sw) || a.Got >= a.Count) continue;
            string no = Blocked(m);
            if (no != null) { Loader.Log(m.Name + ": start_also " + Glue.SwitchName(sw) + " not counted - " + no); return false; }
            a.Got++;
            hit = true;
            Loader.Log(m.Name + ": start_also " + (i + 1) + ", " + Glue.SwitchName(sw) + ": " + a.Got + " of " + a.Count);
        }
        return hit;
    }

    // A start rule fired for m: one more toward its start_count.
    void Fire(CMode m, string why, bool isSwitch = false, bool count = true) {
        if (m.Running || m.Pending != null || !Playing()) return;
        string no = Blocked(m);
        if (no != null) { Loader.Log(m.Name + ": " + why + " - not counted (" + no + ")"); return; }
        int need = Need(m);                      // PAD-2130: the start count for the player up
        if (count && m.Hits < need) {
            m.Hits++;
            Loader.Log(m.Name + ": " + why + " (" + m.Hits + " of " + need + ")" + Coop.Who());   // PAD-2137: whose side
        }
        if (m.Hits < need) return;
        int waiting = m.StartAlso.Count(a => a.Got < a.Count);
        if (isSwitch && waiting > 0) { Loader.Log(m.Name + ": start shots made - waiting for " + waiting + " start_also line(s)"); return; }
        Earned(m, why);
    }

    // PAD-2367: m's start is earned: it starts now, or with start_at when a ball next hits one of its switches.
    internal void Earned(CMode m, string why, bool picked = false) {
        if (m.Select && m.SelectButtons.Count == 3 && !picked) {      // PAD-2493: once every mode has had its look
            if (!selWant.Any(x => x.Key == m)) selWant.Add(new KeyValuePair<CMode, string>(m, why));
            return;
        }
        if (m.StartAt.Count == 0) { StartMode(m); return; }
        if (m.Pending != null) return;
        m.Pending = why;
        m.PendingSide = Coop.Side(Glue.Player());
        m.Hits = 0;
        foreach (var a in m.StartAlso) a.Got = 0;
        Loader.Log(m.Name + ": start (" + why + ") waits for a ball on " + Names(m.StartAt));
    }

    // ------------------------------------------------------------------ PAD-2493: starts_on = select, ends_on = clock
    const int SelectSeconds = 10, SelectHeld = 9, SelectMax = 12, SelectRgb = 0xffd24a;      // Stern's (sdk/mode_file.c)
    readonly List<KeyValuePair<CMode, string>> selWant = new List<KeyValuePair<CMode, string>>();

    // The modes whose start was just earned (by a hit of sw), in a list to pick from. One that cannot open leaves their
    // counts met: the next hit asks again.
    void PickFrom(int sw) {
        var items = new List<KeyValuePair<CMode, string>>();
        foreach (var kv in selWant) {
            string not = kv.Key.Running ? "it is running" : kv.Key.Pending != null ? "it waits for its ball" : Blocked(kv.Key);
            if (not != null) Loader.Log("mode list: " + kv.Key.Name + " is not listed: " + not);
            else if (items.Count < SelectMax) items.Add(kv);
        }
        selWant.Clear();
        if (items.Count == 0) return;
        string names = string.Join(", ", items.Select(x => x.Key.Name).ToArray());
        var busy = All.FirstOrDefault(m => m.Running);
        string no = Blocks.Menu != null ? "a menu is up" : PadVideo.Any() ? "a video mode plays" : !Playing() ? "no ball is in play"
                  : busy != null ? busy.Name + " is running" : null;
        if (no != null) { Loader.Log("mode list: not opened (" + no + "): " + names); return; }
        var first = items[0].Key;
        bool held = first.SelectHold.Contains(sw) && Glue.BallsInPlay() <= 1;
        string title = items.Select(x => x.Key.SelectTitle).FirstOrDefault(x => x.Length > 0) ?? "CHOOSE A MODE";
        // rows that would read the same (a title of title.cfg's) show the modes' names
        var rows = items.Select(x => items.Count(y => y.Key.Title0 == x.Key.Title0) > 1 ? x.Key.Name : x.Key.Title0).ToList();
        Loader.Log("mode list: \"" + title + "\" open on " + (sw < 0 ? "-" : Glue.SwitchName(sw)) + ": " + names + " (" +
            (held ? "the ball held, the flippers off" : "the flippers still flip") + ")");
        Blocks.ListOpen(first, title, rows, SelectRgb, first.SelectButtons.Select(n => Glue.SwitchName(n)).ToArray(),
            held ? SelectHeld : SelectSeconds, held, at => {
                Loader.Log("mode list: " + items[at].Key.Name + " picked");
                foreach (var x in items) {
                    x.Key.Hits = 0;
                    foreach (var a in x.Key.StartAlso) a.Got = 0;
                }
                Earned(items[at].Key, items[at].Value, true);
            });
    }

    static int LeftSecs(CMode m) { return (int)Math.Ceiling(Math.Max(0f, m.EndsAt - PadTime.Now)); }

    // The ball is over and m is not: its clock runs on; its lamps, music, picture and panel leave the bonus to the game
    // and come back with the player's next ball.
    void Carry(CMode m) {
        m.Carried = true;
        m.MbServed = false;                      // it comes back with one ball
        try { HandBack(m); } catch (Exception e) { Loader.Log(m.Name + ": hand back: " + e.Message); }
        if (shown == m) shown = null;
        Loader.Log(m.Name + ": the ball ended and it runs on, " + LeftSecs(m) + " s left (ends_on = clock)");
    }

    // The next ball: a mode carried over goes on, or ends with another player up.
    void CarryOn() {
        foreach (var m in All) {
            if (!m.Carried) continue;
            int up = Glue.Player();
            if (up != m.RunPlayer) { Stop(m, "player " + (up + 1) + " is up"); continue; }
            m.Carried = false;
            Loader.Log(m.Name + ": goes on in the new ball, " + LeftSecs(m) + " s left");
            foreach (var g in m.Groups) g.Phase = -1;
            try { Files.Music(this, m, true); Files.Show(this, m, true); } catch (Exception e) { Loader.Log(m.Name + ": files: " + e); }
            shown = m;
            Draw();
        }
    }

    // What a mode has of the game's, given back: at its end, and between the balls it runs through.
    void HandBack(CMode m) {
        Mix.Ended(m);                            // PAD-2367
        Files.Music(this, m, false);
        Files.Show(this, m, false);
        foreach (var g in m.Groups) foreach (var l in g.Names) Glue.LampRelease(l);
        if (m.Groups.Count > 0) Loader.Log(m.Name + ": lamps handed back to the game");
        Unhold(m);
        if (m.BallSave > 0 && m.MbBalls == 0) Glue.BallSaveOff(m.BallSave);
    }

    // PAD-2367: a switch hit: the starts waiting for a ball there. One is only for the player (or team) who earned it.
    void BallAt(int sw) {
        foreach (var m in All) {
            if (m.Pending == null || m.Running || !m.StartAt.Contains(sw) || PadHold.Waits(m) != null) continue;
            string why = m.Pending, who = Coop.Game != 0 ? "side " : "player ";
            int side = Coop.Side(Glue.Player());
            m.Pending = null;
            if (m.PendingSide != side) {
                Loader.Log(m.Name + ": start (" + why + ") dropped: " + who + m.PendingSide + " earned it, " + who + side + " is up");
                continue;
            }
            Loader.Log(m.Name + ": a ball on " + Names(new List<int> { sw }) + " - it starts here");
            StartMode(m);
        }
    }

    // start_on: ball_start, first_ball, last_ball, valid_playfield, ball_saved, extra_ball, multiball_end
    public void GameEvent(string ev) {
        Loader.Log("game event " + ev);
        if (ev == "ball_saved" && HasBlocks) Blocks.BallSaved();      // PAD-2743
        var over = All.Where(m => m.Running && m.EndEvent == ev).ToList();       // PAD-2493
        foreach (var m in over) Stop(m, "game event " + ev);
        foreach (var m in All)
            if (!over.Contains(m) && m.StartOn.Contains(ev)) Fire(m, "start_on " + ev);
    }

    // The trough, the shooter lane, the buttons and the coin door are not the playfield.
    static readonly string[] NotPlayfield = { "trough", "shooter", "plunge", "launch", "flipper", "eos", "start",
        "coin", "door", "tilt", "slam", "outhole", "drain", "button", "service", "volume", "menu", "eject",
        "enter", "exit", "up", "down" };

    // by the switch's own words (right_inlane, LEFT FLIPPER EOS): a word that is, or starts with, one
    // of those (long ones only, so "upper" is not "up")
    public static bool IsPlayfield(int sw) {
        // PAD-2164: LeftFlipper reads as two words, and a word with "flip" in it (lflip, FlipL) is a flipper
        var name = System.Text.RegularExpressions.Regex.Replace(Glue.SwitchName(sw) ?? "", "([a-z0-9])([A-Z])", "$1 $2");
        var words = name.ToLowerInvariant().Split(new[] { '_', ' ', '-' },
            StringSplitOptions.RemoveEmptyEntries);
        foreach (var w in words) {
            if (w.Contains("flip")) return false;
            foreach (var x in NotPlayfield)
                if (w == x || (x.Length > 3 && w.StartsWith(x))) return false;
        }
        return words.Length > 0;
    }

    void Combo(CMode m, int sw, float now) {
        if (m.Combo.Count < 2 || m.Running) return;
        if (m.ComboAt > 0 && m.ComboSeconds > 0 && now - m.ComboTime > m.ComboSeconds) m.ComboAt = 0;
        if (m.Combo[m.ComboAt] == sw) { m.ComboAt++; m.ComboTime = now; }
        else if (m.Combo[0] == sw) { m.ComboAt = 1; m.ComboTime = now; }
        if (m.ComboAt >= m.Combo.Count) { m.ComboAt = 0; Fire(m, "start_combo made"); }
    }

    // Ten times a second while a ball is in play: the player's score, extra balls, the balls in
    // play (a multiball's end) and the game's running modes (start_after).
    void Rules(float now) {
        if (!Playing() || now - rulesAt < 0.1f) return;
        rulesAt = now;
        int player = Glue.Player();
        long score = Glue.PlayerScore();
        if (Coop.Game != 0) { score = Coop.SideScore(player, score); player = Coop.Side(player); }   // PAD-2137: the side's
        foreach (var m in All)
            if (m.StartScore > 0 && score >= m.StartScore && !m.ScoreFired.Contains(player) && PadHold.Waits(m) == null) {
                m.ScoreFired.Add(player);
                Fire(m, "start_score " + m.StartScore + " reached (" + score + (Coop.Game != 0 ? ", the team's scores" : "") + ")");
            }
        int extra = Glue.ExtraBallsAwarded();
        if (extra >= 0) {
            if (extraSeen >= 0 && extra > extraSeen) GameEvent("extra_ball");
            extraSeen = extra;
        }
        int inPlay = Glue.BallsInPlay();
        if (inPlay > 1) {
            if (mbSince == 0f) mbSince = now;
            if (now - mbSince >= 0.5f) mbWas = true;
        } else {
            mbSince = 0f;
            if (mbWas && inPlay >= 0 && !PadHold.Multiball()) { mbWas = false; GameEvent("multiball_end"); }
        }
        if (Wiz != null) Wiz.Look();             // PAD-2367
        if (!All.Any(m => m.StartAfter.Count > 0)) return;
        var running = new HashSet<string>(Glue.RunningModes().Select(x => x.ToLowerInvariant()));
        if (lastRunning != null)
            foreach (var ended in lastRunning.Where(x => !running.Contains(x)).ToList())
                foreach (var m in All)
                    if (m.StartAfter.Contains(ended) || m.StartAfter.Contains("any")) Fire(m, "start_after " + ended + " ended");
        lastRunning = running;
    }

    public void OnBallEnd(string why) {
        if (PadRoom.On != null && why == "tilt") PadRoom.On.Tilt();     // PAD-2529
        if (bhost != null) bhost.FlippersYield(true);      // PAD-2369
        if (ballLive) try { PadAccess.BallEnd(Glue.Player(), Glue.PlayerScore()); } catch (Exception) { }   // PAD-2138: spoken scores
        if (ballLive && Feed.On != null) Feed.On.BallEnd();
        if (ballLive && Trace.On != null) Trace.On.BallEnd();
        if (ballLive && HasBlocks) Blocks.BallEnd();
        BallCount();                             // PAD-2496
        ballLive = false;
        IdlePause.Release("the ball ended");     // PAD-2164: the game's timers back as they were
        selWant.Clear();                         // PAD-2493
        if (Blocks != null) Blocks.ListClose(why);
        foreach (var m in All) {
            if (m.Carried) continue;
            if (m.Running && m.EndsOn == "clock" && m.EndsAt > PadTime.Now && !PadVideo.Playing(m)) Carry(m);
            else Stop(m, why);
        }
        Draw();
        PadHold.Tick(true);                      // PAD-2487
        Practice.BallEnd();                      // PAD-2132: the flippers back on
    }

    public void OnGameEnd() {
        GameIsOver = true;
        if (PadRoom.On != null) PadRoom.On.Over();         // PAD-2529
        if (Feed.On != null && ballLive) Feed.On.BallEnd();
        if (Trace.On != null) { if (ballLive) Trace.On.BallEnd(); Trace.On.GameOver(); }
        EndModes();
        if (Feed.On != null) Feed.On.GameEnd();  // PAD-2137: after the modes' ends, their online end counts in the report
        if (Boards.On != null) Boards.On.GameEnd();        // PAD-2293: after the modes' ends too
        Coop.GameEnd();                          // PAD-2137: the team's result, and co-op's records
        if (HasBlocks) Blocks.GameEnd();         // PAD-2133: the last player's saved values
        if (Challenge != null) Loader.Log("challenge game of " + Challenge.Name + " over");
        Challenge = null;
        Practice.GameEnd();                      // PAD-2132: after the feed, which posts no practice game
    }

    // The game is over: the ball's blocks end and every mode stops.
    void EndModes() {
        if (ballLive && HasBlocks) Blocks.BallEnd();
        BallCount();                             // PAD-2496
        ballLive = false;
        IdlePause.Release("the game ended");     // PAD-2164
        selWant.Clear();                         // PAD-2493
        if (Blocks != null) Blocks.ListClose("the game ended");
        foreach (var m in All) Stop(m, "the game ended");
        PadHold.Tick(true);                      // PAD-2487
    }

    // For the titles that do not announce a game or a ball (Evil Dead), or announce them with
    // calls whose arguments differ between titles (Texas Chainsaw, Halloween, Ultraman): what
    // the game says now, once a frame.  A new game when it goes active; a ball when the player
    // or the ball number changes while it is; the ball's end on tilt.
    public void Track(bool active, int player, int ball, bool tilted) {
        if (active && !tActive) { OnNewGame(); tPlayer = tBall = -1; }
        if (!active && tActive) OnGameEnd();
        if (active && ball > 0 && (player != tPlayer || ball != tBall)) {
            if (ballLive) OnBallEnd("the ball ended");
            tPlayer = player; tBall = ball;
            // past the last ball the count goes up once more, for the initials: no ball is served (PAD-2747)
            int of = Glue.BallsPerGame();
            if (!tilted && (of <= 0 || ball <= of)) OnBallStart();
        }
        if (tilted && !tTilted && ballLive) OnBallEnd("tilt");
        tActive = active; tTilted = tilted;
    }

    internal bool Playing() { return ballLive && Glue.HasPlayers(); }
    internal bool Tilted { get { return tTilted; } }      // PAD-2580

    public void OnSwitch(int sw) {
        if (!Playing()) return;
        if (MenuAte(sw)) return;             // PAD-2369
        try { PadSounds.Shot(sw); } catch (Exception e) { Loader.Log("sounds: " + e); }        // PAD-2134: sounds on shots
        try { IdlePause.Saw(sw); } catch (Exception e) { Loader.Log("idle_pause: " + e); }    // PAD-2164: play
        if (PadVideo.Any()) return;          // PAD-1675: the ball is held; the buttons are the video mode's
        BallAt(sw);                              // PAD-2367: a start waiting for a ball here
        float now = PadTime.Now;
        // PAD-2496: a playfield switch in the ball's first second is the game's own (Halloween resets its drop targets
        // as it serves), not the ball
        if (!validSeen && now - ballAt >= 1f && IsPlayfield(sw)) {
            validSeen = true; validAt = now;
            Loader.Log("the ball is on the playfield: " + Glue.SwitchName(sw));
            GameEvent("valid_playfield");
        }
        var ran = HasBlocks ? new HashSet<IBMode>(All.Where(x => x.Running).Cast<IBMode>()) : null;
        foreach (var m in All) {
            if (m.Running) {
                if (HasBlocks && (Blocks.CodeShot(m, Glue.SwitchName(sw)) || !m.Running)) continue;      // PAD-2495: its code took it
                RunningSwitch(m, sw);
                long value;
                if (m.Running && Value(m, sw, out value)) Shot(m, sw, value);
                if (m.Running && m.EndShots.Contains(sw)) Stop(m, "end shot " + Glue.SwitchName(sw));
                continue;
            }
            Combo(m, sw, now);
            bool also = AlsoHit(m, sw);
            if (!m.Running && m.Start.Contains(sw)) Fire(m, "start switch " + Glue.SwitchName(sw) + " hit", true);
            else if (also && !m.Running && m.Hits >= Need(m)) Fire(m, "start_also met on " + Glue.SwitchName(sw), true, false);
        }
        if (ran != null) Blocks.Switch(Glue.SwitchName(sw), ran);     // PAD-2039: shot, switch and combo blocks, the lit switch
        if (selWant.Count > 0) PickFrom(sw);     // PAD-2493
    }

    internal void StartMode(CMode m) {
        if (Blocks != null) Blocks.ListClose(m.Name + " starts");      // PAD-2493
        m.Carried = false;
        LampGroups(m);
        m.Hits = 0;
        m.ComboAt = 0;
        m.RanThisBall = m.RanThisGame = true;
        m.RunsGame++;
        m.Pending = null; m.MbTold = false;      // PAD-2367
        Wizard.Started(m);
        foreach (var a in m.StartAlso) a.Got = 0;
        foreach (var a in m.SoundAt) a.Done = false;
        m.Running = true;
        PadHold.Started(m);                      // PAD-2487
        m.Made = 0;
        m.Total = 0;
        ApplyLevels(m);                          // PAD-2130: the player up's handicap and the difficulty
        Coop.Online(m, 0, -1);                   // PAD-2137: online start
        m.EndsAt = m.Seconds > 0 ? PadTime.Now + m.Seconds : 0f;
        Files.EndClipOff("a mode started");      // PAD-2492
        PickByMode(m);
        if (m.Blk != null) { m.Title = m.Title0; m.K["music"] = m.Music0; }    // PAD-2039: a run starts with its own
        Loader.Log(m.Name + ": STARTED (" + (m.Seconds > 0 ? m.Seconds + " s" : "until the ball ends") + ")");
        PadBot.Log(m, "START (" + m.Seconds + " s)");      // PAD-2579
        m.StartedAt = PadTime.Now;
        Mix.Started(this, m);                    // PAD-2367
        Sound(m, "sound_start");
        m.RunPlayer = Glue.Player();             // PAD-2293
        Cards.Count("modes_started", m.RunPlayer, 1);    // PAD-2496
        m.MbServed = false; m.OneSince = 0f; m.Added = 0;
        try { Files.Music(this, m, true); Files.Show(this, m, true); } catch (Exception e) { Loader.Log(m.Name + ": files: " + e); }
        Coil(m, "coil_start");
        if (m.HoldWhen == "start") Hold(m);
        if (m.BallSave > 0) Save(m, m.BallSave, 1);
        if (m.MbBalls > 0 && m.MbOn.Count == 0) Multiball(m);
        shown = m;
        if (m.Video != null) PadVideo.Begin(this, m);            // PAD-1675
        if (m.Blk != null && HasBlocks) Blocks.Started(m);
        Draw();
    }

    // ------------------------------------------------------------------ handicap and difficulty (PAD-2130)
    // The start count for the player up.
    int Need(CMode m) {
        int n = m.StartCount;
        if (n <= 1 || m.HcOff) return n;
        int h, d;
        PadLevels.Of(Glue.Player(), out h, out d);
        return Cards.Scale(PadLevels.Scale(n, h, d, true), Cards.Ability(Glue.Player()), true);
    }

    // m's clock, shots to finish and ball saves for the player up, from the values as written.
    void ApplyLevels(CMode m) {
        m.Seconds = m.Seconds0; m.Complete = m.Complete0; m.BallSave = m.BallSave0; m.MbSave = m.MbSave0;
        LevelsOf(m);
        var c = Cards.Of(Glue.Player());         // PAD-2496: then the player's character
        if (c == null || c.Ability == "none") return;
        if (!m.HcOff) { m.Seconds = Cards.Scale(m.Seconds, c.Ability, false); m.Complete = Cards.Scale(m.Complete, c.Ability, true); }
        if (c.Ability == "mode_save") m.BallSave = Math.Max(Cards.Save, m.BallSave);
        Loader.Log("\"" + m.Name + "\": " + c.Name + " (" + c.Ability + "): " + m.Seconds + " s, shots to finish " + m.Complete +
                   ", ball save " + m.BallSave + " s");
    }

    void LevelsOf(CMode m) {
        if (!(PadLevels.HcOn || PadLevels.DfOn) || m.HcOff) return;
        int p = Glue.Player(), h, d;
        PadLevels.Of(p, out h, out d);
        m.Seconds = PadLevels.Scale(m.Seconds0, h, d, false);
        m.Complete = PadLevels.Scale(m.Complete0, h, d, true);
        m.BallSave = Math.Min(120, PadLevels.Scale(m.BallSave0, h, d, false));
        m.MbSave = Math.Min(120, PadLevels.Scale(m.MbSave0, h, d, false));
        Loader.Log("\"" + m.Name + "\": player " + (p + 1) + " handicap " + PadLevels.Signed(h) + ", difficulty " +
            PadLevels.DfNames[d] + ": " + m.Seconds + " s (" + m.Seconds0 + "), shots to finish " + m.Complete + " (" +
            m.Complete0 + "), starts " + Need(m) + " (" + m.StartCount + "), ball save " + m.BallSave + " s (" +
            m.BallSave0 + "), multiball save " + m.MbSave + " s (" + m.MbSave0 + ")");
    }

    // ------------------------------------------------------------------ PAD-2496: characters, and the game's own ball save
    List<int> charButtons = new List<int>();
    bool saveDone;                               // this ball's own save has had its change
    float validAt;                               // when the ball first hit the playfield; 0 before

    // the ball is over: how long it was in play, for the longest ball
    void BallCount() {
        if (ballLive && validSeen) Cards.Count("longest_ball", Glue.Player(), (long)(PadTime.Now - validAt));
    }

    // A player of a co-op or teams game picks a character at their first ball, while it waits to be launched. Launching it
    // takes the one shown.
    void PickCharacter() {
        if (Cards.Chars.Count == 0 || Blocks == null) return;
        if (Blocks.Menu != null) {
            if (Blocks.Menu.Heads != null && validSeen) { Loader.Log("characters: the ball is in play"); Blocks.MenuPick(); }
            return;
        }
        if (Coop.Game == 0 || validSeen || charButtons.Count != 3 || !Playing() || PadVideo.Any()) return;
        int p = Glue.Player();
        if (p < 0 || p > 3 || Cards.Of(p) != null || Glue.NumPlayers() < 2 || All.Any(m => m.Running && !m.Carried)) return;
        var rows = Cards.Choices();
        Loader.Log("characters: player " + (p + 1) + " picks from " + string.Join(", ", rows.Select(i => Cards.Chars[i].Name).ToArray()));
        Blocks.ListOpen(null, "", rows.Select(i => Cards.Chars[i].Name).ToList(), SelectRgb,
            charButtons.Select(n => Glue.SwitchName(n)).ToArray(), Cards.PickSeconds, false, at => {
                Cards.Take(p, rows[at]);
                Loader.Log("characters: player " + (p + 1) + " is " + Cards.Of(p).Name + " (" + Cards.Of(p).Ability + ")");
            }, rows.Select(i => Cards.Head(p, i)).ToList());
    }

    // The game's own ball save, longer or shorter by the player's level and character, once a ball: when it runs; or,
    // where the game gives none, started 2 s into the ball.
    void OwnSave(float now) {
        if (saveDone || !Playing() || Practice.Game != null || PlayerNames.Waiting()) return;      // PAD-2690: a name may bring a level
        int p = Glue.Player(), h, d;
        PadLevels.Of(p, out h, out d);
        int add = PadLevels.HcSave[h + 3] + (Cards.Ability(p) == "ball_save" ? Cards.Save : 0);
        if (add == 0) { saveDone = validSeen; return; }
        double left = Glue.BallSaveLeft();
        if (All.Any(m => m.Running && m.BallSave > 0) || Blocks.Menu != null || (!validSeen && left <= 0)) return;
        if (left <= 0 && (add < 0 || now - validAt < 2f)) return;
        if (!validSeen && Cards.Chars.Count > 0 && Coop.Game != 0) return;       // a character still to be picked may change it
        saveDone = true;
        double to = Math.Max(0.0, Math.Max(0.0, left) + add);
        Glue.BallSaveSet(to);
        Loader.Log("ball save: player " + (p + 1) + "'s is " + to.ToString("0.0", CultureInfo.InvariantCulture) + " s, the game's own " +
                   Math.Max(0.0, left).ToString("0.0", CultureInfo.InvariantCulture) + " s and " + PadLevels.Signed(add));
    }

    // PAD-1675: a video mode's play ended by itself, won or lost: the mode ends with it
    public void EndVideo(CMode m, string word) {
        if (HasBlocks && m.Blocks != null) Blocks.VideoDone(m, word == "won", PadVideo.LastScore, PadVideo.LastPaid);      // PAD-2369
        Stop(m, word);
    }

    // What a hit of sw pays while m runs: the first shot_points line holding it, else points when
    // it is one of the shots; false when it does not score (PAD-1508).
    bool Value(CMode m, int sw, out long value) {
        foreach (var kv in m.ShotPoints) if (kv.Key.Contains(sw)) { value = kv.Value; return true; }
        value = m.Points;
        return m.Shots.Contains(sw);
    }

    void Shot(CMode m, int sw, long value) {
        long got = Score(m.Rising ? value * (m.Made + 1) : value);
        m.Made++;
        m.Total += got;
        Loader.Log(m.Name + ": shot " + m.Made + (m.Complete > 0 ? " of " + m.Complete : "") + " on " +
            Glue.SwitchName(sw) + ": " + got + " points (player score " + Glue.PlayerScore() + ")");
        Coop.Online(m, 1, sw);                   // PAD-2137: online shot
        if (m.ShotEvery == 0 || m.Made % m.ShotEvery == 0) Sound(m, "sound_shot");
        Coil(m, "coil_shot");
        if (m.HoldWhen == "shots") Hold(m);
        shown = m;
        if (m.Blk != null && HasBlocks) Blocks.AnyShot(m, Glue.SwitchName(sw));
        if (!m.Running) return;
        if (m.Complete > 0 && m.Made >= m.Complete) {
            long bonus = m.CompletePoints > 0 ? Score(m.CompletePoints) : 0;
            m.Total += bonus;
            Loader.Log(m.Name + ": COMPLETED, bonus " + bonus + ", mode total " + m.Total);
            Sound(m, "sound_complete");
            Coil(m, "coil_complete");
            Stop(m, null);
            return;
        }
        Draw();
    }

    internal void Stop(CMode m, string why) {
        if (!m.Running) return;
        if (PadVideo.Playing(m)) PadVideo.Finish(this, why ?? "the mode ended", true);   // PAD-1675: from outside
        m.Running = m.Carried = false;
        m.EndedAt = PadTime.Now;           // cooldown (PAD-1508)
        // PAD-2137: online won (completed, its end shot, a video mode won, or its clock run out when it has neither an
        // end shot nor shots to finish), then online end
        bool won = (why == null && m.Complete > 0 && m.Made >= m.Complete) || why == "won" ||
                   (why != null && why.StartsWith("end shot", StringComparison.Ordinal)) ||
                   (why == "time ran out" && m.EndShots.Count == 0 && m.Complete <= 0);
        if (won) Coop.Online(m, 2, -1);
        Coop.Online(m, 3, -1);
        foreach (var x in All)                   // a mode inside this one ends with it (PAD-1508)
            if (x.InsideMode == m && x.Running) Stop(x, "the mode it runs inside ended");
        if (why != null) {
            Loader.Log(m.Name + ": ended (" + why + "), " + m.Made + " shot(s), total " + m.Total);
            Sound(m, "sound_end");
        }
        if (m.Blk != null && HasBlocks) {        // PAD-2039: its end blocks, then what it took goes back
            try { Blocks.Ended(m, why); } catch (Exception e) { Loader.Log(m.Name + ": blocks: " + e.Message); }
            bhost.Release(m);
        }
        Cards.Count("mode_points", m.RunPlayer, m.Total);      // PAD-2496: with its end blocks' points
        if (won) Cards.Count("modes_won", m.RunPlayer, 1);
        PadBot.Log(m, "END (" + (why ?? "completed") + "): " + m.Made + " shots, total " + m.Total);      // PAD-2579
        if (Feed.On != null) Feed.On.Result(m, won);          // PAD-2750
        if (Boards.On != null) Boards.On.Result(m, won);      // PAD-2293: with its end blocks' points
        Types.Ran(m);                            // PAD-2367
        try {
            HandBack(m);
            Files.EndClip(this, m);              // PAD-2492
        } catch (Exception e) { Loader.Log(m.Name + ": hand back: " + e.Message); }
        if (shown == m) shown = All.FirstOrDefault(x => x.Running && !x.Carried);
        Draw();
    }

    public void Frame() {
        float now = PadTime.Now;
        if (PadBot.Dir != null) try { PadBot.Tick(this); } catch (Exception e) { Loader.Log("bot: " + e); }   // PAD-2579
        if (PadButtons.On) try { PadButtons.Tick(); } catch (Exception e) { Loader.Log("remote buttons: " + e); }   // PAD-2373
        try { PadPage.Tick(); } catch (Exception e) { Loader.Log("settings page: " + e); }   // PAD-2130
        try { Practice.Tick(this); } catch (Exception e) { Loader.Log("practice: " + e); }    // PAD-2132
        try { IdlePause.Tick(this, Playing()); } catch (Exception e) { Loader.Log("idle_pause: " + e); }   // PAD-2164
        try { PadQuiet.Tick(); } catch (Exception e) { Loader.Log("quiet hours: " + e); }     // PAD-2488
        try { PadCaptions.Tick(); } catch (Exception e) { Loader.Log("captions: " + e); }     // PAD-2489
        try { Coop.Tick(); } catch (Exception e) { Loader.Log("co-op: " + e); }               // PAD-2137
        try { Types.Tick(); } catch (Exception e) { Loader.Log("game types: " + e); }           // PAD-2367
        try { PadAttract.Tick(); } catch (Exception e) { Loader.Log("attract items: " + e); }   // PAD-2136
        try { PadThemes.Tick(); } catch (Exception e) { Loader.Log("themes: " + e); }           // PAD-2497
        try { PadSounds.Tick(); } catch (Exception e) { Loader.Log("sounds: " + e); }           // PAD-2134
        if (PadAccess.Any) try { PadAccess.Tick(this); } catch (Exception e) { Loader.Log("accessibility: " + e); }   // PAD-2138
        if (Trace.On != null) Trace.On.Poll();         // PAD-1806: the switches, before the modes react
        if (Feed.On != null) {
            Feed.On.Poll();                        // PAD-2101: the scores, for the score feed
            if (Feed.On.IsLive && Feed.On.InGame) Feed.On.Modes(All.Where(m => m.Running && !m.Carried).Select(m => m.Name));   // PAD-2633
        }
        if (PadRoom.On != null) try { PadRoom.Tick(); } catch (Exception e) { Loader.Log("room lights: " + e); PadRoom.On = null; }   // PAD-2529
        if (PlayerNames.On != null) try { PlayerNames.On.Tick(); } catch (Exception e) { Loader.Log("names: " + e); }   // PAD-2467
        if (PadChat.On != null) try { PadChat.On.Tick(this); } catch (Exception e) { Loader.Log("chat: " + e); }   // PAD-2580
        if (Boards.On != null) Boards.On.Read();       // PAD-2293
        if (Photos.On != null) try { Photos.On.Tick(); } catch (Exception e) { Loader.Log("photos: " + e); Photos.On = null; }   // PAD-2466
        if (placeEarly.Count > 0 && now - placeEarlyAt > 2f) PlaceEarly(false);    // PAD-2042
        try { PadVideo.Tick(this); } catch (Exception e) { Loader.Log("video mode: " + e); }   // PAD-1675
        // the port report's points scale, 2 s into a ball: Texas Chainsaw sets its playfield
        // multiplier in its own ball-started event, after the ball number this saw change
        if (ballLive && now - ballAt > 2f) Port.Measure(this);
        try { PadHold.Tick(false); } catch (Exception e) { Loader.Log("the game's own modes: " + e); }   // PAD-2487
        Rules(now);
        if (Wiz != null) try { Wiz.Draw(Playing()); } catch (Exception e) { Loader.Log("progress board: " + e.Message); }   // PAD-2367
        Files.Poll();
        try { Mix.Tick(this, Playing()); } catch (Exception e) { Loader.Log("the ball and the game's sound: " + e); }   // PAD-2367
        foreach (var m in All) {
            if (!m.Running) continue;
            if (m.MbServed && m.MbOn.Count > 0) m.EndsAt = 0f;      // the balls came: the clock stops
            if (m.EndsAt > 0)                     // sound_at (PAD-1508): a sound at N seconds left
                foreach (var a in m.SoundAt)
                    if (!a.Done && a.Secs < m.Seconds && m.EndsAt - now <= a.Secs) {
                        a.Done = true;
                        Loader.Log(m.Name + ": " + a.Secs + " s left - sound_at " + a.Sound);
                        Sound(m, "sound_at", a.Sound);
                    }
            if (m.EndsAt > 0 && now >= m.EndsAt) { Stop(m, "time ran out"); continue; }
            if (m.Carried) continue;              // PAD-2493: between two balls only its clock runs
            try { BallsTick(m, now); foreach (var g in m.Groups) LampsTick(m, g, now); } catch (Exception e) { Loader.Log(m.Name + ": " + e.Message); }
            if (m.Held && now >= m.HeldUntil) Unhold(m);
        }
        try { PickCharacter(); OwnSave(now); } catch (Exception e) { Loader.Log("co-op: " + e); }      // PAD-2496
        if (selWant.Count > 0) PickFrom(-1);     // PAD-2493: earned by a score, an event or a mode of the game's
        if (bhost != null) {                     // PAD-2493: the mode list, with no mode made of blocks
            try { bhost.Tick(); Blocks.Paused = IdlePause.Held; if (HasBlocks) Blocks.Tick(); else Blocks.MenuTick(PadTime.Now); } catch (Exception e) { Loader.Log("blocks: " + e); }
        }
        if (shown != null && shown.Running && panel != null) panel.Timer(shown);
        // a queued callout: the game's queue sets voice_channel.clip and plays it when the channel is free
        if (queued.Count > 0) {
            var vc = Glue.VoiceChannel();
            if (vc != null && vc.clip != null && queued[0] == vc.clip.name) {
                Loader.Log("callout " + vc.clip.name + " handed to the game's voice channel (Play, playing " + vc.isPlaying + ")");
                queued.RemoveAt(0);
            }
        }
    }

    // ------------------------------------------------------------------ lamps, coils, balls (PAD-1424)
    void RunningSwitch(CMode m, int sw) {
        if (m.MbOn.Contains(sw) && !m.MbServed) Multiball(m);
        if (m.AddBall.Contains(sw) && m.Added < m.AddTimes) {
            m.Added++;
            Loader.Log(m.Name + ": add a ball on " + Glue.SwitchName(sw) + " (" + m.Added + " of " + m.AddTimes + "): " + Glue.AddBalls(1));
            Save(m, Math.Max(2, m.MbBalls > 0 ? m.MbSave : 2), Math.Max(2, Glue.BallsInPlay() + 1));
        }
        if (m.HoldWhen == "switches" && m.HoldOn.Contains(sw)) Hold(m);
    }

    // Our colour on the mode's lamps, blinking lamp_blink times a second; set again four times a
    // second (the game's own lighting writes the same lamps on titles with no layer of ours).
    // PAD-1508: lamp_pattern solid / blink / pulse (the colour rising and falling, ten steps a
    // second) / chase (one lamp at a time, in the lamps line's order), lamp_blink its rate.
    void LampsTick(CMode m, LampGroup g, float now) {
        string pat = g.Pattern;
        float rate = g.Blink > 0 ? g.Blink : 4f, t = now - m.StartedAt;
        int phase = pat == "blink" ? (int)(t * rate * 2f) % 2
                  : pat == "chase" ? (int)(t * rate) % g.Names.Count
                  : pat == "pulse" ? (int)(t * 10f) : 0;
        if (phase == g.Phase && now - g.At < 0.25f) return;
        bool first = g.Phase < 0;
        g.Phase = phase; g.At = now;
        var off = new Color32(0, 0, 0, 255);
        var c = pat == "blink" && phase != 0 ? off : g.Color;
        if (pat == "pulse") {
            float ph = (t * rate) % 1f, lv = ph < 0.5f ? ph * 2f : (1f - ph) * 2f;
            c = new Color32((byte)(g.Color.r * lv), (byte)(g.Color.g * lv), (byte)(g.Color.b * lv), 255);
        }
        var missing = new List<string>();
        for (int i = 0; i < g.Names.Count; i++)
            if (!PadAccess.Light(g.Names[i], pat == "chase" && i != phase ? off : c)) missing.Add(g.Names[i]);   // PAD-2138
        if (traceLamps && (pat == "pulse" || pat == "chase"))      // proof runs: a trace_lamps file in the mode folder
            Loader.Log(m.Name + ": lamps " + pat + (pat == "chase" ? " lit " + phase : " level " + c.r + "," + c.g + "," + c.b));
        if (first)
            Loader.Log(m.Name + ": lamps " + string.Join(" ", g.Names.Where(x => !missing.Contains(x)).ToArray()) + " lit #" +
                g.Hex + ", " + pat + (pat != "solid" ? " at " + rate + " a second" : "") +
                (missing.Count > 0 ? "; not this game's lamps: " + string.Join(" ", missing.ToArray()) : ""));
    }

    void Coil(CMode m, string key) {
        var w = Words(m.Get(key, ""));
        if (w.Length == 0) return;
        string how = Glue.CoilPulse(w[0], w.Length > 1 ? Int(w[1]) : 0);
        Loader.Log(m.Name + ": " + key + " " + w[0] + (how == null ? ": not one of this game's coils" : " pulsed (" + how + ")"));
    }

    void Hold(CMode m) {
        if (m.HoldCoil == null) return;
        if (!m.HoldsOk) { Loader.Log(m.Name + ": coil_hold " + m.HoldCoil + " refused: title.cfg has no coil_holds = on"); return; }
        string how = Glue.CoilHold(m.HoldCoil, m.HoldPower);
        if (how == null) { Loader.Log(m.Name + ": coil_hold " + m.HoldCoil + ": not one of this game's coils"); return; }
        m.Held = true;
        m.HeldUntil = PadTime.Now + m.HoldMs / 1000f;
        Loader.Log(m.Name + ": holding " + m.HoldCoil + " for " + m.HoldMs + " ms at " + m.HoldPower + " of 32 (" + how + ")");
    }

    void Unhold(CMode m) {
        if (!m.Held) return;
        m.Held = false;
        Glue.CoilRelease(m.HoldCoil);
        Loader.Log(m.Name + ": let go of " + m.HoldCoil);
    }

    void Save(CMode m, int secs, int balls) {
        Loader.Log(m.Name + ": ball save " + secs + " s (" + balls + " ball(s)): " + Glue.BallSave(secs, balls));
    }

    void Multiball(CMode m) {
        int have = Math.Max(1, Glue.BallsInPlay());
        m.MbServed = true; m.MbSeen = false; m.MbAt = PadTime.Now; m.OneSince = 0f;
        Loader.Log(m.Name + ": multiball, " + m.MbBalls + " balls in play wanted, " + have + " now" +
            (m.MbBalls > have ? ": " + Glue.AddBalls(m.MbBalls - have) : ""));
        if (m.MbSave > 0) Save(m, m.MbSave, Math.Max(2, m.MbBalls));       // every ball in play
    }

    // A multiball of ours ends the mode once one ball is left for 2 s, after its ball save and 3 s more,
    // counted from when the game has the balls in play (a trough still loading a ball serves ours late);
    // balls that never come in 20 s end it too.
    void BallsTick(CMode m, float now) {
        if (!m.MbServed) return;
        if (!m.MbSeen) {
            if (Glue.BallsInPlay() > 1) { m.MbSeen = true; m.MbAt = now; Loader.Log(m.Name + ": the balls are in play"); }
            else if (now - m.MbAt > 20f && m.MbLast) {       // PAD-2367
                if (!m.MbTold) Loader.Log(m.Name + ": FAULT - no second ball was served; it plays on with one ball (multiball_until = last_ball)");
                m.MbTold = true;
            } else if (now - m.MbAt > 20f) Stop(m, "the multiball's balls never came");
            return;
        }
        if (now - m.MbAt < m.MbSave + 3) return;
        if (Glue.BallsInPlay() <= 1) {
            if (m.OneSince == 0f) m.OneSince = now;
            else if (now - m.OneSince >= 2f && m.MbLast) {   // PAD-2367
                if (!m.MbTold) Loader.Log(m.Name + ": one ball left: it plays on to the last ball (multiball_until = last_ball)");
                m.MbTold = true;
            } else if (now - m.OneSince >= 2f) Stop(m, "one ball left");
        } else m.OneSince = 0f;
    }

    // ------------------------------------------------------------------ the game's scoring
    public long Score(long points) {
        if (points > 0 && Cards.Ability(Glue.Player()) == "double_points") points *= Cards.Times;       // PAD-2496
        long before = Glue.PlayerScore();
        Glue.Award((points + Scale / 2) / Scale);
        return Glue.PlayerScore() - before;
    }

    // ------------------------------------------------------------------ the game's callouts
    void Sound(CMode m, string key, string name = null) {
        if (name == null && (m.ByNow == null || !m.ByNow.TryGetValue(key, out name))) name = m.Get(key, "");   // PAD-2492
        if (name.Length == 0) return;
        if (Files.IsSound(name)) { Files.PlaySound(this, m, key, name); return; }
        string how;
        string watch = Glue.Voice(name, out how);
        if (how == null) { Loader.Log(m.Name + ": " + key + " " + name + ": no such callout in this game"); return; }
        Mix.Mine(watch);                          // PAD-2367: heard though the game's own are not
        if (!string.IsNullOrEmpty(watch)) queued.Add(watch);
        Loader.Log(m.Name + ": " + key + " " + name + " " + how);
    }

    // ------------------------------------------------------------------ the panel
    void Draw() {
        try {
            if (shown == null || !shown.Running || shown.Get("panel", "middle") == "none" || !BPlayer.PanelOn(shown)) {
                if (panel != null) panel.Show(false);
                return;
            }
            if (panel == null) panel = new Panel();
            panel.Set(shown);
        } catch (Exception e) { Loader.Log("panel: " + e.Message); }
    }
}

// PAD-2130: the player's handicap and the custom mode difficulty.  tools/jjp_emu/mkjjpmodes.py level_scale is
// the reference (and the P-ROC runtime's padmodes_proc.py): every runtime works it out the same way.  title.cfg:
// handicap = on | off | <p1> [p2 p3 p4] (-3 .. +3), difficulty = on | off | very_easy .. extra_hard; the
// operator's choices from the settings page (PadPage) are kept in pad_settings.cfg and read after title.cfg.
public static class PadLevels {
    public const int Players = 4;
    public static readonly int[] HcTime = { 70, 80, 90, 100, 110, 120, 130 };            // -3 .. +3
    public static int[] HcShare = HcTime, HcSave = new int[7];     // PAD-2496: handicap_levels, handicap_ball_save
    public static readonly string[] DfKeys = { "very_easy", "easy", "medium", "hard", "extra_hard" };
    public static readonly string[] DfNames = { "Very Easy", "Easy", "Medium", "Hard", "Extra Hard" };
    public static readonly int[] DfTime = { 125, 110, 100, 90, 75 };                      // Stern's DIFF_TIMER_PCT
    public const int DfMedium = 2;
    public const string SettingsFile = "pad_settings.cfg";
    public static bool HcOn, DfOn;
    public static int[] Hc = new int[Players];
    public static int Df = DfMedium;
    public static string SavePath;
    // PAD-2137: title.cfg coop = on | coop | teams puts a Co-op Play row on the page (mkjjpmodes.py COOP_ROW)
    public static readonly string[] CoNames = { "Off", "Co-op", "Teams" };
    public static readonly string[] CoKeys = { "off", "coop", "teams" };
    public static bool CoOn;
    public static int CoDef = 1, Co = 1;
    // PAD-2133: a Saved Progress row (Keep, Clear) when a mode keeps a saved variable (title.cfg saved = 1, the build's)
    public static readonly string[] SvNames = { "Keep", "Clear" };
    public static readonly string[] SvKeys = { "keep", "clear" };
    public const string SvRow = "Saved Progress";
    public const string SvHelp = "Clear wipes saved mode progress. Clear by default.";
    public const string SvFile = "pad_saved.progress";
    public static bool SvOn;
    public static int Sv = 1;
    public static SavedStore Store;
    // PAD-2131: title.cfg competition = on puts a Prolonged Competition row (Off, On; Off by default) on the page,
    // Stern's COMPETITION / UNTIL POWERED OFF (mkjjpmodes.py COMP_ROW).  A competition game: no handicap, difficulty
    // Medium, no co-op or teams, Unity's random seeded at each ball start, the score feed's "competition".
    public static readonly string[] CpNames = { "Off", "On" };
    public const string CpRow = "Prolonged Competition";
    public const string CpHelp = "Fair games for all until it is switched off. Off by default.";
    public const int CpSeed = 2131000;           // + the ball number: the seed of a competition game's ball
    public static bool CpOn, CpWas;
    // PAD-2164: INACTIVITY PAUSES TIMERS (title.cfg idle_pause = on): Off / On, On by default (IdlePause)
    public const string IpRow = "Inactivity Pauses Timers";
    public const string IpHelp = "Timers wait after 6 seconds with no play. On by default.";
    public static bool IpOn;
    public static int Ip = 1;
    public static int Cp, CpGame;
    // PAD-2132: practice mode (title.cfg practice = on): the Practice Mode, Practice Ball Save and Practice Auto Quit
    // rows, in core/practice.py's steps, kept in pad_settings.cfg as practice, prsave and prquit
    public static bool PrOn;
    public static int PrEn = 1, PrSave = 0, PrQuit = 15;
    public static readonly int[] PrSaves = Enumerable.Range(0, 13).Select(i => i * 5).ToArray();
    public static readonly int[] PrQuits = Enumerable.Range(0, 25).Select(i => i * 5).ToArray();
    static int PrStep(string s, int[] steps, int dflt) {
        int v;
        if (!int.TryParse((s ?? "").Trim(), NumberStyles.None, CultureInfo.InvariantCulture, out v)) return dflt;
        return steps.OrderBy(x => Math.Abs(x - v)).First();
    }
    static string[] PrSecs(int[] steps) { return steps.Select(x => x == 0 ? "Off" : x + " s").ToArray(); }

    [DllImport("libc.so.6")] static extern int rename(string from, string to);

    public static string Signed(int v) { return (v >= 0 ? "+" : "") + v.ToString(CultureInfo.InvariantCulture); }

    // handicap = on | off | <p1> [p2 p3 p4]: false when it cannot be read
    public static bool ParseHandicap(string v, out bool on, out int[] lv) {
        string w = (v ?? "").Trim().ToLowerInvariant();
        on = false; lv = new int[Players];
        if (w == "" || w == "off" || w == "no") return true;
        on = true;
        if (w == "on" || w == "yes") return true;
        var got = w.Split(new[] { ' ', '\t', ',' }, StringSplitOptions.RemoveEmptyEntries);
        if (got.Length > Players) return false;
        for (int i = 0; i < got.Length; i++) {
            int x;
            if (!System.Text.RegularExpressions.Regex.IsMatch(got[i], @"^[-+]?\d+$") ||
                !int.TryParse(got[i], NumberStyles.AllowLeadingSign, CultureInfo.InvariantCulture, out x) || x < -3 || x > 3)
                return false;
            lv[i] = x;
        }
        return true;
    }

    // PAD-2496: "a b c d e f" for -3 -2 -1 +1 +2 +3 -> seven numbers with zero for level 0; null when it cannot be read
    public static int[] ParseSix(string v, int lo, int hi, int zero) {
        var got = (v ?? "").Split(new[] { ' ', '\t', ',' }, StringSplitOptions.RemoveEmptyEntries);
        if (got.Length != 6) return null;
        var o = new int[7]; o[3] = zero;
        for (int i = 0; i < 6; i++) {
            int x;
            if (!int.TryParse(got[i], NumberStyles.AllowLeadingSign, CultureInfo.InvariantCulture, out x) || x < lo || x > hi)
                return null;
            o[i < 3 ? i : i + 1] = x;
        }
        return o;
    }

    // difficulty = on | off | very_easy ... extra_hard (or its name): false when it cannot be read
    public static bool ParseDifficulty(string v, out bool on, out int d) {
        string w = (v ?? "").Trim().ToLowerInvariant();
        on = false; d = DfMedium;
        if (w == "" || w == "off" || w == "no") return true;
        on = true;
        if (w == "on" || w == "yes") return true;
        for (int i = 0; i < DfKeys.Length; i++)
            if (w == DfKeys[i] || w == DfNames[i].ToLowerInvariant()) { d = i; return true; }
        return false;
    }

    // PAD-2137: coop = on | off | coop | teams -> on, and the default (1 Co-op, 2 Teams); false when it cannot be read
    public static bool ParseCoop(string v, out bool on, out int d) {
        string w = (v ?? "").Trim().ToLowerInvariant();
        on = false; d = 1;
        if (w == "" || w == "off" || w == "no") return true;
        on = true;
        if (w == "on" || w == "yes" || w == "coop" || w == "co-op") return true;
        if (w == "teams" || w == "team") { d = 2; return true; }
        on = false;
        return false;
    }

    // n seconds (or, with count, a count of shots) at handicap h and difficulty d; 0 stays 0, never below 1
    public static int Scale(int n, int h, int d, bool count) {
        if (n <= 0) return n;
        long th = HcShare[h + 3], td = DfTime[d];
        if (count) { th = 200 - th; td = 200 - td; }
        return (int)Math.Max(1L, (n * th * td + 5000) / 10000);
    }

    // (handicap, difficulty) for player index p (0 = player 1)
    public static void Of(int p, out int h, out int d) {
        if (CpGame != 0) { h = 0; d = DfMedium; return; }        // PAD-2131: a competition game: no handicap, Medium
        h = HcOn && p >= 0 && p < Players ? Hc[p] : 0;
        int named = PlayerNames.Level(p);                        // PAD-2690: the level that came with the player's name
        if (named != 0) h = named;                               // goes before the operator's
        d = DfOn ? Df : DfMedium;
    }

    // The game's own folder for what it keeps (staticVars.safe_location: /game/ on a machine, on the titles that
    // have it), else Unity's persistent data folder, else the mode folder.
    public static string Folder(string modeDir) {
        try {
            foreach (var a in AppDomain.CurrentDomain.GetAssemblies()) {
                Type t = null;
                try { t = a.GetType("staticVars", false); } catch (Exception) { }
                if (t == null) continue;
                const BindingFlags any = BindingFlags.Public | BindingFlags.NonPublic | BindingFlags.Static;
                object v = null;
                var f = t.GetField("safe_location", any);
                if (f != null) v = f.GetValue(null);
                else { var p = t.GetProperty("safe_location", any); if (p != null) v = p.GetValue(null, null); }
                var s = v as string;
                if (!string.IsNullOrEmpty(s) && Directory.Exists(s)) return s;
            }
        } catch (Exception) { }
        try {
            string d = Application.persistentDataPath;
            if (!string.IsNullOrEmpty(d)) { Directory.CreateDirectory(d); return d; }
        } catch (Exception) { }
        return modeDir ?? ".";
    }

    // The levels title.cfg asks for, then the operator's saved choices over them.
    public static void Load(Dictionary<string, string> title, string modeDir) {
        PadThemes.Read(modeDir);              // PAD-2497: so do the themes
        PadSounds.Read(modeDir);              // PAD-2134: sounds.cfg's music modes put their rows on the page too
        PadAccess.Load(title, modeDir);       // PAD-2138: Color Blind, Spoken Scores
        PadQuiet.Load(title);                 // PAD-2488
        PadCaptions.Load(title, modeDir);                 // PAD-2489
        string hv = PadRuntime.Get(title, "handicap", ""), dv = PadRuntime.Get(title, "difficulty", "");
        bool hon, don;
        int[] lv;
        int d;
        if (!ParseHandicap(hv, out hon, out lv)) {
            Loader.Log("title.cfg handicap = " + hv + ": not -3 to 3 for up to 4 players; no handicap");
            hon = false; lv = new int[Players];
        }
        if (!ParseDifficulty(dv, out don, out d)) {
            Loader.Log("title.cfg difficulty = " + dv + ": not a difficulty; no difficulty");
            don = false; d = DfMedium;
        }
        HcOn = hon; Hc = lv; DfOn = don; Df = d;
        string hl = PadRuntime.Get(title, "handicap_levels", "").Trim();            // PAD-2496
        HcShare = hl == "" ? HcTime : ParseSix(hl, 25, 175, 100);
        if (HcShare == null) {
            Loader.Log("title.cfg handicap_levels = " + hl + ": want six percentages, 25 to 175; the usual ones");
            HcShare = HcTime;
        }
        string hs = PadRuntime.Get(title, "handicap_ball_save", "").Trim().ToLowerInvariant();
        HcSave = hs == "" || hs == "off" || hs == "no" ? new int[7] : ParseSix(hs, -30, 60, 0);
        if (HcSave == null) {
            Loader.Log("title.cfg handicap_ball_save = " + hs + ": want six numbers of seconds, -30 to 60; none");
            HcSave = new int[7];
        }
        string cv = PadRuntime.Get(title, "coop", "");          // PAD-2137
        bool con;
        int cd;
        if (!ParseCoop(cv, out con, out cd)) Loader.Log("title.cfg coop = " + cv + ": want on, off, coop or teams; no co-op");
        CoOn = con; CoDef = Co = cd;
        Cards.Load(k => PadRuntime.Get(title, k, ""), CoOn, Loader.Log);       // PAD-2496
        string pw = PadRuntime.Get(title, "competition", "").Trim().ToLowerInvariant();     // PAD-2131
        CpOn = pw == "on" || pw == "yes";
        Cp = CpGame = 0; CpWas = false;
        string iv = PadRuntime.Get(title, "idle_pause", "").Trim().ToLowerInvariant();      // PAD-2164
        IpOn = iv == "on" || iv == "yes";
        Ip = 1;
        PrOn = PadRuntime.Get(title, "practice", "off").Trim().ToLowerInvariant() == "on";    // PAD-2132
        PrEn = 1; PrSave = 0; PrQuit = 15;
        if (!(HcOn || DfOn || CoOn || CpOn || IpOn || PrOn || PadQuiet.On || PadCaptions.On || PadSounds.Rowed || PadThemes.Rowed || PadAccess.Any)) return;     // PAD-2164, PAD-2138
        SavePath = Path.Combine(Folder(modeDir), SettingsFile);
        Dictionary<string, string> got = null;
        if (File.Exists(SavePath)) {
            try { got = PadRuntime.Parse(File.ReadAllText(SavePath)); }
            catch (Exception) { Loader.Log("settings: " + SavePath + " cannot be read; title.cfg's levels"); }
        }
        if (got != null) {
            for (int p = 0; p < Players; p++) {
                int x;
                string s;
                if (got.TryGetValue("hcap" + (p + 1), out s) &&
                    int.TryParse(s, NumberStyles.AllowLeadingSign, CultureInfo.InvariantCulture, out x) && x >= -3 && x <= 3)
                    Hc[p] = x;
            }
            string ds;
            if (got.TryGetValue("difficulty", out ds) && Array.IndexOf(DfKeys, ds) >= 0) Df = Array.IndexOf(DfKeys, ds);
            string cs;
            if (CoOn && got.TryGetValue("coop", out cs) && Array.IndexOf(CoKeys, cs) >= 0) Co = Array.IndexOf(CoKeys, cs);
            string ps;
            CpWas = CpOn && got.TryGetValue("competition", out ps) && ps == "on";     // PAD-2131: Off again (CompBoot)
            if (IpOn && got.TryGetValue("idle_pause", out ps)) Ip = ps.Trim() == "off" ? 0 : 1;   // PAD-2164
            PadThemes.Saved(got);                                        // PAD-2497
            PadSounds.Saved(got);                                        // PAD-2134
            PadAccess.Saved(got);                                        // PAD-2138
            PadQuiet.Saved(got);                                         // PAD-2488
            PadCaptions.Saved(got);                                         // PAD-2489
            if (PrOn && got.TryGetValue("practice", out ps)) PrEn = ps.Trim() == "off" ? 0 : 1;
            if (PrOn && got.TryGetValue("prsave", out ps)) PrSave = PrStep(ps, PrSaves, 0);
            if (PrOn && got.TryGetValue("prquit", out ps)) PrQuit = PrStep(ps, PrQuits, 15);
        } else {                                                         // PAD-2577: a theme can be worn before anything is saved
            var none = new Dictionary<string, string>();
            PadThemes.Saved(none);
            PadSounds.Saved(none);
        }
        Loader.Log("handicap " + Now() + " (title.cfg, then " + (got != null ? SavePath : "nothing saved in " + SavePath) + ")");
    }

    // "handicap +1 0 0 0, difficulty Easy" as the log says it
    public static string Now() {
        return (HcOn ? string.Join(" ", Hc.Select(Signed).ToArray()) : "off") + ", difficulty " + (DfOn ? DfNames[Df] : "off") +
               (CoOn ? ", co-op play " + CoNames[Co] : "") +     // PAD-2137
               (CpOn ? ", prolonged competition " + CpNames[Cp] : "") +   // PAD-2131
               (IpOn ? ", inactivity pauses timers " + CpNames[Ip] : "") +   // PAD-2164
               (PrOn ? ", practice " + (PrEn == 1 ? "On" : "Off") + " (ball save " + PrSave + " s, auto quit " + PrQuit + " s)" : "") +   // PAD-2132
               PadQuiet.Now() + PadCaptions.Now() + PadThemes.Now() + PadSounds.Now() + PadAccess.Now();                // PAD-2134, PAD-2138
    }

    // pad_settings.cfg, written to a file beside it and renamed over it
    public static void Save() {
        var sb = new StringBuilder("# PAD custom mode settings, changed on the machine (PAD-2130)\n");
        if (HcOn) for (int p = 0; p < Players; p++) sb.Append("hcap" + (p + 1) + " = " + Hc[p].ToString(CultureInfo.InvariantCulture) + "\n");
        if (DfOn) sb.Append("difficulty = " + DfKeys[Df] + "\n");
        if (CoOn) sb.Append("coop = " + CoKeys[Co] + "\n");            // PAD-2137
        if (CpOn) sb.Append("competition = " + (Cp != 0 ? "on" : "off") + "\n");   // PAD-2131
        if (IpOn) sb.Append("idle_pause = " + (Ip != 0 ? "on" : "off") + "\n");    // PAD-2164
        PadQuiet.SaveLines(sb);                                        // PAD-2488
        PadCaptions.SaveLines(sb);                                        // PAD-2489
        PadThemes.SaveLines(sb);                                       // PAD-2497
        PadSounds.SaveLines(sb);                                       // PAD-2134
        PadAccess.SaveLines(sb);                                       // PAD-2138
        ModeSetting.SaveLines(sb);                                     // PAD-2367
        if (SvOn) sb.Append("saved_progress = " + SvKeys[Sv] + "\n");  // PAD-2133
        if (PrOn) sb.Append("practice = " + (PrEn == 1 ? "on" : "off") + "\nprsave = " + PrSave + "\nprquit = " + PrQuit + "\n");  // PAD-2132
        string tmp = SavePath + ".tmp";
        File.WriteAllText(tmp, sb.ToString());
        bool moved = false;
        try { moved = rename(tmp, SavePath) == 0; } catch (Exception) { }
        if (!moved) {
            if (File.Exists(SavePath)) File.Delete(SavePath);
            File.Move(tmp, SavePath);
        }
    }

    // The page's rows: label, value texts, the value now, and what picking value i does
    public class Row { public string Label; public string[] Values; public int At; public Action<int> Put; public string Help = ""; }

    // PAD-2367: where the page saves, known even when title.cfg switches on no row of ours
    public static string SettingsPath(string modeDir) {
        if (SavePath == null) SavePath = Path.Combine(Folder(modeDir), SettingsFile);
        return SavePath;
    }

    public static List<Row> Rows() {
        var rows = new List<Row>();
        if (HcOn)
            for (int p = 0; p < Players; p++) {
                int q = p;
                rows.Add(new Row { Label = "Player " + (p + 1) + " Handicap",
                    Values = Enumerable.Range(-3, 7).Select(x => x == 0 ? "0" : Signed(x)).ToArray(),
                    At = Hc[p] + 3, Put = i => Hc[q] = i - 3 });
            }
        if (DfOn) rows.Add(new Row { Label = "Custom Mode Difficulty", Values = (string[])DfNames.Clone(), At = Df, Put = i => Df = i });
        if (CoOn) rows.Add(new Row { Label = "Co-op Play", Values = (string[])CoNames.Clone(), At = Co, Put = i => Co = i });   // PAD-2137
        if (CpOn) rows.Add(new Row { Label = CpRow, Values = (string[])CpNames.Clone(), At = Cp, Put = i => Cp = i });   // PAD-2131
        if (IpOn) rows.Add(new Row { Label = IpRow, Values = (string[])CpNames.Clone(), At = Ip, Put = i => Ip = i });   // PAD-2164
        PadQuiet.AddRows(rows);                                        // PAD-2488
        PadCaptions.AddRows(rows);                                        // PAD-2489
        if (SvOn) rows.Add(new Row { Label = SvRow, Values = (string[])SvNames.Clone(), At = Sv, Put = i => Sv = i });   // PAD-2133
        if (PrOn) {                                                    // PAD-2132
            rows.Add(new Row { Label = "Practice Mode", Values = new[] { "Off", "On" }, At = PrEn, Put = i => PrEn = i });
            rows.Add(new Row { Label = "Practice Ball Save", Values = PrSecs(PrSaves), At = Math.Max(0, Array.IndexOf(PrSaves, PrSave)), Put = i => PrSave = PrSaves[i] });
            rows.Add(new Row { Label = "Practice Auto Quit", Values = PrSecs(PrQuits), At = Math.Max(0, Array.IndexOf(PrQuits, PrQuit)), Put = i => PrQuit = PrQuits[i] });
        }
        PadThemes.AddRows(rows);                                       // PAD-2497
        PadSounds.AddRows(rows);                                       // PAD-2134: Music Mode, Mode n Loudness
        PadAccess.AddRows(rows);                                       // PAD-2138: Color Blind, Spoken Scores
        ModeSetting.AddRows(rows);                                     // PAD-2367: the modes' own
        return rows;
    }

    // PAD-2133: saved progress.  The row is on when title.cfg says saved = 1 or a mode keeps a saved variable; then
    // the operator's choice (pad_settings.cfg saved_progress, missing = Clear), the store (pad_saved.progress beside
    // it) and the boot's check of the row.  The game's own factory reset leaves the store alone.
    public static void Saved(Dictionary<string, string> title, string modeDir, bool blocksSave) {
        SvOn = PadRuntime.Get(title, "saved", "0").Trim() == "1" || blocksSave;
        Sv = 1; Store = null;
        if (!SvOn) return;
        if (SavePath == null) SavePath = Path.Combine(Folder(modeDir), SettingsFile);
        string sv;
        try {
            if (File.Exists(SavePath) && PadRuntime.Parse(File.ReadAllText(SavePath)).TryGetValue("saved_progress", out sv) &&
                Array.IndexOf(SvKeys, sv) >= 0) Sv = Array.IndexOf(SvKeys, sv);
        } catch (Exception) { }
        Store = new SavedStore(Loader.Log, () => PadTime.Now);
        Store.Load(Path.Combine(Path.GetDirectoryName(SavePath) ?? ".", SvFile));
        SavedCheck("boot");
    }

    // PAD-2131: power on ends a competition: a saved On is written back Off (after Saved, so its row is kept)
    public static void CompBoot() {
        if (!CpOn) return;
        if (!CpWas) { Loader.Log("competition: power on - the row is Off"); return; }
        CpWas = false; Cp = 0;
        try { Save(); Loader.Log("competition: power on - row was On, now Off"); }
        catch (Exception e) { Loader.Log("competition: power on - row was On, FAIL - " + SavePath + " NOT saved: " + e.Message); }
    }

    // PAD-2131: Prolonged Competition as it is now, for this game (before co-op's)
    public static void CompGameStart() {
        CpGame = CpOn ? Cp : 0;
        if (CpOn) Loader.Log("competition: game start - " + (CpGame != 0 ? "On: no handicap, no co-op, the draws seeded at each ball"
                                                                          : "Off: a standard game"));
    }

    // PAD-2131: a competition game's ball: Unity's random seeded from the ball number alone
    public static void CompBall(int ball) {
        if (CpGame == 0) return;
        int seed = CpSeed + Math.Max(0, ball);
        UnityEngine.Random.InitState(seed);
        Loader.Log("competition: ball " + ball + " - the game's random draws reseeded (seed " + seed + ")");
    }

    // The Saved Progress row read Clear: the store emptied, the row Keep again (saved in pad_settings.cfg).
    public static void SavedCheck(string when) {
        if (Store == null || Sv != 1) return;
        Store.Clear("SAVED PROGRESS read Clear");
        Sv = 0;
        try { Save(); } catch (Exception e) { Loader.Log("settings: " + SavePath + " NOT saved: " + e.Message); }
        Loader.Log("saved progress: cleared (SAVED PROGRESS read Clear, " + when + "); the row is Keep again");
    }
}

// PAD-2367: a mode's `setting = key | Label | values | default | help` lines (JJP's operator menu rows) are rows of the
// settings page; blocks read them.  Saved as "set.<mode file>.<key> = <place>"; a title.cfg line is one row all share.
public class ModeSetting {
    public string Id, Key, Label, Help = "";
    public string[] Values;
    public int At;
    public bool Numeric;
    // what a mode reads: a number row's number, else the choice's place (0: the first)
    public long Read() { return Numeric ? long.Parse(Values[At], CultureInfo.InvariantCulture) : At; }

    public static List<ModeSetting> All = new List<ModeSetting>();

    // one line -> its row, or null (mkjjpmodes.parse_setting is the check's)
    public static ModeSetting Parse(string line) {
        var f = line.Split(new[] { '|' }, 5).Select(x => x.Trim()).ToArray();
        if (f.Length < 3 || f[0] == "" || f[1] == "" || f[2] == "") return null;
        var vals = new List<string>();
        var r = System.Text.RegularExpressions.Regex.Match(f[2], @"^(-?\d{1,9})\s*-\s*(-?\d{1,9})(?:\s+by\s+(\d{1,9}))?$");
        if (r.Success) {
            long st = r.Groups[3].Success ? Math.Max(1, long.Parse(r.Groups[3].Value)) : 1, hi = long.Parse(r.Groups[2].Value);
            for (long v = long.Parse(r.Groups[1].Value); v <= hi && vals.Count < 64; v += st) vals.Add(v.ToString(CultureInfo.InvariantCulture));
        } else vals = f[2].Split(',').Select(x => x.Trim()).Where(x => x.Length > 0).Take(64).ToList();
        if (vals.Count == 0) return null;
        int at = f.Length > 3 ? vals.FindIndex(x => string.Equals(x, f[3], StringComparison.OrdinalIgnoreCase)) : 0;
        return new ModeSetting { Key = f[0], Label = f[1], Values = vals.ToArray(), At = Math.Max(0, at),
                                 Help = f.Length > 4 ? f[4] : "", Numeric = r.Success };
    }

    static IEnumerable<string> Lines(string v) { return (v ?? "").Split('\n').Where(x => x.Trim().Length > 0); }

    // every mode's rows, with what the operator saved
    public static void Load(List<CMode> modes, Dictionary<string, string> title, string modeDir) {
        All = new List<ModeSetting>();
        if (!modes.Any(m => m.Get("setting", "").Length > 0)) return;
        string path = PadLevels.SettingsPath(modeDir);
        var got = new Dictionary<string, string>();
        try { if (File.Exists(path)) got = PadRuntime.Parse(File.ReadAllText(path)); }
        catch (Exception) { Loader.Log("settings: " + path + " cannot be read; the modes' own defaults"); }
        var shared = new HashSet<string>(Lines(PadRuntime.Get(title, "setting", "")));
        foreach (var m in modes)
            foreach (var ln in Lines(m.Get("setting", ""))) {
                var row = Parse(ln);
                if (row == null) { Loader.Log(m.File + ": setting " + ln + ": cannot be read; skipped"); continue; }
                row.Id = (shared.Contains(ln) ? "title" : Path.GetFileNameWithoutExtension(m.File)) + "." + row.Key;
                var had = All.FirstOrDefault(x => x.Id == row.Id);
                if (had == null) {
                    string s;
                    int at;
                    if (got.TryGetValue("set." + row.Id.ToLowerInvariant(), out s) &&
                        int.TryParse(s, NumberStyles.None, CultureInfo.InvariantCulture, out at) && at < row.Values.Length) row.At = at;
                    All.Add(had = row);
                    Loader.Log("setting " + row.Id + ": " + row.Label + " = " + row.Values[row.At]);
                }
                m.Settings[row.Key] = had;
            }
    }

    public static void AddRows(List<PadLevels.Row> rows) {
        foreach (var x in All) {
            var y = x;
            rows.Add(new PadLevels.Row { Label = y.Label, Values = (string[])y.Values.Clone(), At = y.At, Put = i => y.At = i, Help = y.Help });
        }
    }

    public static void SaveLines(System.Text.StringBuilder sb) {
        foreach (var x in All) sb.Append("set." + x.Id + " = " + x.At + "\n");
    }
}

// PAD-2367: a picture line of start_all's progress board
public class BoardPic {
    public string Mode = "", Lit = "", Unlit = "";
    public int[] At;
}

// PAD-2367: start_all and its progress board, JJP's keys (tools/jjp_emu/MODES.md): a game mode counts for the player up
// when it starts with a ball in play, one the game starts with the ball too.  When one ends, and at a ball's start, the
// board shows which are played, as long as no mode of ours and none of the counted ones runs.
public class Wizard {
    readonly PadRuntime r;
    readonly bool any;
    HashSet<string> running;            // the game's modes at the last look, none at a ball's start
    string key = "";                    // what is on the screen now

    public Wizard(PadRuntime r) {
        this.r = r;
        foreach (var m in r.All) Read(m);
        any = r.All.Any(m => m.AllOf.Count > 0);
    }

    static string[] Words(string s) { return s.Split((char[])null, StringSplitOptions.RemoveEmptyEntries); }
    static bool Number(string s) { double d; return double.TryParse(s.TrimEnd('%'), NumberStyles.Float, CultureInfo.InvariantCulture, out d); }

    static void Read(CMode m) {
        foreach (var part in m.Get("start_all", "").Split(',')) {
            string k = PadRuntime.PlaceKey(part);
            if (k.Length > 0 && !m.AllOf.Contains(k)) m.AllOf.Add(k);
        }
        int n;
        int.TryParse(m.Get("start_all_count", "0"), out n);
        m.AllNeed = n > 0 ? Math.Min(n, m.AllOf.Count) : m.AllOf.Count;
        if (m.AllOf.Count == 0) return;
        var whole = Files.Box(m.Get("progress_at", "0 0 100 100"));
        int.TryParse(m.Get("progress_seconds", "5"), out n);
        m.BoardSecs = Math.Max(1, n);
        if (m.Get("progress_picture", "").Length > 0) m.Board.Add(new BoardPic { Lit = m.Get("progress_picture", ""), At = whole });
        foreach (var ln in m.Get("progress", "").Split('\n')) {
            var w = Words(ln).ToList();
            if (w.Count == 0) continue;
            var at = whole;
            if (w.Count >= 6 && w.Skip(w.Count - 4).All(Number)) {
                at = Files.Box(string.Join(" ", w.Skip(w.Count - 4).ToArray()));
                w = w.Take(w.Count - 4).ToList();
            }
            if (w.Count < 2 || w.Count > 3 || !m.AllOf.Contains(PadRuntime.PlaceKey(w[0]))) {
                Loader.Log(m.File + ": progress " + ln + ": not <a start_all mode> <picture> [<unlit picture>] [x y w h]; skipped");
                continue;
            }
            m.Board.Add(new BoardPic { Mode = PadRuntime.PlaceKey(w[0]), Lit = w[1], Unlit = w.Count > 2 ? w[2] : "", At = at });
        }
        Loader.Log("mode " + m.File + " start_all: " + m.AllNeed + " of " + string.Join(" ", m.AllOf.ToArray()) + "; progress board: " +
            (m.Board.Count > 0 ? m.Board.Count + " picture(s), " + m.BoardSecs + " s" : "none"));
    }

    // the start_all modes the player up (or their side) has played
    public static List<string> Got(CMode m) {
        List<string> l;
        return m.AllGot.TryGetValue(Coop.Side(Glue.Player()), out l) ? l : new List<string>();
    }

    public void NewGame() {
        foreach (var m in r.All) { m.AllGot.Clear(); m.BoardLit = ""; m.BoardUntil = 0f; }
        running = null;
    }

    // our mode starts: with its count met, that count is used
    public static void Started(CMode m) {
        m.BoardUntil = 0f; m.BoardLit = "";
        if (m.AllOf.Count > 0 && Got(m).Count >= m.AllNeed) m.AllGot.Remove(Coop.Side(Glue.Player()));
    }

    public void BallStart() {
        if (!any) return;
        running = new HashSet<string>();
        foreach (var m in r.All) {
            m.BoardLit = ""; m.BoardUntil = 0f;
            if (m.AllOf.Count == 0 || Got(m).Count == 0) continue;
            Up(m, "ball start");
            Check(m);
        }
    }

    // ten times a second with a ball in play
    public void Look() {
        if (!any) return;
        var now = new HashSet<string>(Glue.RunningModes().Select(PadRuntime.PlaceKey));
        var was = running;
        running = now;
        if (was == null) return;
        foreach (var m in r.All)                 // PAD-2487: the game's mode it waited for is over
            if (m.AllWait && PadHold.Waits(m) == null) Check(m);
        foreach (var m in r.All)
            if (m.BoardLit.Length > 0 && was.Contains(m.BoardLit) && !now.Contains(m.BoardLit)) {
                string k = m.BoardLit;
                m.BoardLit = "";
                Up(m, k + " ended");
            }
        int side = Coop.Side(Glue.Player());
        foreach (var k in now) {
            if (was.Contains(k)) continue;
            foreach (var m in r.All) {
                if (!m.AllOf.Contains(k) || Got(m).Contains(k)) continue;
                if (!m.AllGot.ContainsKey(side)) m.AllGot[side] = new List<string>();
                m.AllGot[side].Add(k);
                Loader.Log(m.Name + ": " + (Coop.Game != 0 ? "side " : "player ") + side + " played " + k + " - " +
                    m.AllGot[side].Count + " of " + m.AllNeed + " (start_all)");
                if (m.Board.Any(b => b.Mode == k)) m.BoardLit = k;
                Check(m);
            }
        }
    }

    void Check(CMode m) {
        if (m.Running || m.Pending != null || Got(m).Count < m.AllNeed) return;
        string no = r.Blocked(m);
        m.AllWait = no != null && PadHold.Waits(m) != null;
        if (no != null) { Loader.Log(m.Name + ": its start_all modes are played - not started (" + no + ")"); return; }
        r.Earned(m, Got(m).Count + " of its " + m.AllOf.Count + " start_all modes played");
    }

    void Up(CMode m, string why) {
        if (m.Board.Count == 0 || m.Running) return;
        m.BoardUntil = PadTime.Now + m.BoardSecs;
        Loader.Log(m.Name + ": progress board for " + m.BoardSecs + " s (" + why + "): " + Got(m).Count + " of " + m.AllNeed);
    }

    // once a frame: the board that is up now, drawn again only when it changes
    public void Draw(bool live) {
        if (!any) return;
        CMode up = null;
        if (live && !r.All.Any(x => x.Running))
            up = r.All.FirstOrDefault(x => x.BoardUntil > PadTime.Now && (running == null || !x.AllOf.Any(running.Contains)));
        var got = up == null ? null : Got(up);
        string k = up == null ? "" : up.File + " " + string.Join(" ", got.ToArray());
        if (k == key) return;
        key = k;
        Files.Board(r, up, up == null ? null : up.Board
            .Select(b => new KeyValuePair<string, int[]>(b.Mode.Length == 0 || got.Contains(b.Mode) ? b.Lit : b.Unlit, b.At))
            .Where(x => x.Key.Length > 0).ToList());
    }
}

// PAD-2130: our settings page.  In attract (no game on), hold both flipper buttons 5 s to open it.  Left flipper
// (on release) = the next row, right flipper (on release) = the next value, both = save and close; 20 s with no
// press saves and closes it too.  The buttons are read as levels once a frame (Glue.SwitchHeld), so it works on
// every title whatever its switch messages; the titles whose glue lets a mode stop a switch (glue_pc.cs: Halloween,
// Ultraman, Texas Chainsaw) keep the flipper buttons from the game while it is open (Owns).
public static class PadPage {
    public const float Hold = 5f, Idle = 20f;
    static int left = -1, right = -1;
    static bool ready, open, chord, opening, lDown, rDown;
    static float heldAt = -1f, last;
    static int row;
    static Panel panel;
    static CMode style;

    public static bool IsOpen { get { return open; } }
    public static bool IsReady { get { return ready; } }            // PAD-2132: the practice menu's buttons and look
    public static int LeftSw { get { return left; } }
    public static int RightSw { get { return right; } }
    public static CMode Style { get { return style; } }
    public static bool Owns(int sw) { return open && sw >= 0 && (sw == left || sw == right); }

    // the left or right flipper button: the game's own names first (Scooby-Doo, Beetlejuice: left_flipper_button;
    // pinballController, Evil Dead: leftFlipper), then any switch that says flipper and the side, not EOS or upper
    internal static int Flipper(string side) {
        string[] names = side == "left"
            ? new[] { "left_flipper_button", "leftFlipper", "flipperLwL", "flipper_button_ll", "LEFT FLIPPER BUTTON", "LEFT FLIPPER" }
            : new[] { "right_flipper_button", "rightFlipper", "flipperLwR", "flipper_button_lr", "RIGHT FLIPPER BUTTON", "RIGHT FLIPPER" };
        foreach (var n in names) { int k = PadRuntime.FindSwitch(n); if (k >= 0) return k; }
        foreach (var s in Glue.Switches()) {
            string low = ((s.Sym ?? "") + " " + (s.Label ?? "")).ToLowerInvariant();
            if (low.Contains("flipper") && low.Contains(side) && !low.Contains("eos") && !low.Contains("upper") && !low.Contains("up_"))
                return s.Num;
        }
        return -1;
    }

    public static void Ready(Dictionary<string, string> title) {
        left = Flipper("left"); right = Flipper("right");
        if (left < 0 || right < 0) {
            Loader.Log("settings page: no flipper buttons found (left " + (left < 0 ? "none" : Glue.SwitchName(left)) + ", right " +
                (right < 0 ? "none" : Glue.SwitchName(right)) + "); title.cfg's levels only");
            return;
        }
        style = new CMode { File = "settings", Name = "settings" };
        foreach (var kv in title) style.K[kv.Key] = kv.Value;          // title.cfg's fonts and colours
        style.K["panel"] = "middle";
        style.K["panel_color"] = "000000";                             // opaque: the attract show stays under it
        style.K["timer_color"] = "ffffff";
        ready = true;
        Loader.Log("settings page ready: hold " + Glue.SwitchName(left) + " and " + Glue.SwitchName(right) + " for " +
            (int)Hold + " s in attract");
    }

    // once a frame
    public static void Tick() {
        if (!ready) return;
        bool l = Glue.SwitchHeld(left), r = Glue.SwitchHeld(right);
        if (l && !lDown) Down(true);
        if (r && !rDown) Down(false);
        if (!l && lDown) Up(true);
        if (!r && rDown) Up(false);
        float now = PadTime.Now;
        if (open) {
            if (!PadRuntime.Attract) Close("a game started");
            else if (now - last >= Idle && !(lDown || rDown)) Close((int)Idle + " s with no press");
            return;
        }
        if (lDown && rDown && PadRuntime.Attract && !PadVideo.Any()) {
            Coop.Hide();                         // PAD-2137: the page over co-op's result
            if (heldAt < 0f) heldAt = now;
            else if (now - heldAt >= Hold && PadLevels.Rows().Count > 0) Open();      // PAD-2367: game types alone have no row
        } else heldAt = -1f;
    }

    static void Down(bool isLeft) {
        if (isLeft) lDown = true; else rDown = true;
        if (lDown && rDown) chord = true;
    }

    static void Up(bool isLeft) {
        if (isLeft) lDown = false; else rDown = false;
        if (!open) return;
        last = PadTime.Now;
        if (chord || opening) {
            if (!(lDown || rDown)) {
                if (opening) opening = false;
                else Close("both flippers");
                chord = false;
            }
            return;
        }
        var rows = PadLevels.Rows();
        if (isLeft) row = (row + 1) % rows.Count;
        else {
            var x = rows[row];
            x.Put((x.At + 1) % x.Values.Length);
            var now = PadLevels.Rows()[row];
            Loader.Log("settings page: " + now.Label + " = " + now.Values[now.At]);
        }
        Draw();
    }

    static void Open() {
        open = true; opening = true; row = 0; last = PadTime.Now; heldAt = -1f;
        Loader.Log("settings page: OPEN");
        Draw();
    }

    static void Close(string why) {
        open = chord = opening = false;
        string saved;
        try { PadLevels.Save(); saved = "saved to " + PadLevels.SavePath; }
        catch (Exception e) { saved = "NOT saved (" + e.Message + ")"; }
        Loader.Log("settings page: CLOSED (" + why + "), " + saved + ": handicap " + PadLevels.Now());
        try { if (panel != null) panel.Show(false); } catch (Exception) { }
    }

    static void Draw() {
        try {
            var rows = PadLevels.Rows();
            var x = rows[row];
            if (panel == null) panel = new Panel();
            style.Title = x.Label.ToUpperInvariant() + "  (" + (row + 1) + " of " + rows.Count + ")";
            panel.Page(style, x.Values[x.At], "LEFT FLIPPER: NEXT  RIGHT FLIPPER: CHANGE\nBOTH FLIPPERS: SAVE AND CLOSE", x.Help.ToUpperInvariant());
        } catch (Exception e) { Loader.Log("settings page: drawing failed: " + e); }
    }
}

// PAD-2132: practice mode (title.cfg practice = on; tools/jjp_emu/jjpmodes.c is the reference).  In attract, hold both
// flipper buttons 1.5 s: a menu of our modes, NORMAL GAME first.  The flippers pick, Start plays the pick: a game whose
// every ball starts it at once and is the player's last (Glue.LastBall), with the Practice Ball Save on it.  1.5 s after
// the mode ends, or when no flipper is pressed for Practice Auto Quit seconds, the flippers go off and the ball drains,
// which ends the game.  The score feed posts nothing of it, and 4 s after it the menu is back on the same pick, so Start
// plays it again.  Holding on to 5 s opens the settings page instead.
// PAD-2164: INACTIVITY PAUSES TIMERS. In one-ball play, Seconds with no playfield switch (PadRuntime.IsPlayfield:
// not the trough, shooter, flippers, Start or the cabinet buttons) holds the game's own timers (Glue.TimersHold, each
// framework its own way) and our modes' clocks; the next playfield switch lets them go. Only what we held is let go.
public static class IdlePause {
    public const float Seconds = 6f;
    static float last, was;
    static bool held;
    public static bool Held { get { return held; } }

    public static void Saw(int sw) {
        if (!PadLevels.IpOn || !PadRuntime.IsPlayfield(sw)) return;
        last = PadTime.Now;
        if (held) Hold(false, "a playfield switch: " + Glue.SwitchName(sw));
    }

    public static void Release(string why) {
        if (held) Hold(false, why);
        last = PadTime.Now;
    }

    static void Hold(bool on, string why) {
        held = on;
        string what = null;
        try { what = Glue.TimersHold(on); } catch (Exception e) { Loader.Log("idle_pause: the game's timers: " + e); }
        if (on) Loader.Log("idle_pause: no switch for " + Seconds + " s - timers paused" +
                           (what == null ? " (our clocks only)" : " (" + what + ")"));
        else Loader.Log("idle_pause: timers resume (" + why + (what != null ? "; " + what : "") + ")");
    }

    public static void Tick(PadRuntime r, bool playing) {
        float now = PadTime.Now, dt = was > 0 && now > was ? now - was : 0f;
        was = now;
        if (!PadLevels.IpOn) return;
        bool multi = playing && Glue.BallsInPlay() > 1;
        if (!playing || PadLevels.Ip == 0 || multi || Mix.Holding) {      // PAD-2367: a mode holds the ball, so no switch can come
            if (held) Hold(false, !playing ? "the ball is over" : Mix.Holding ? "a mode holds the ball" : multi ? "multiball" : "the row is Off");
            last = now;                                     // the count starts again from here
            return;
        }
        if (last <= 0f) last = now;
        if (held) {                                         // our clocks wait too
            foreach (var m in r.All) if (m.Running && m.EndsAt > 0f) m.EndsAt += dt;
            return;
        }
        if (now - last >= Seconds) Hold(true, "");
    }

    // a game's delay that is a timer (a mode's timeout, a hurry-up, the ball save), by its name; ejects, checks,
    // searches and the like run on, so a ball held in a scoop is still let go
    static readonly string[] TimerWords = { "timer", "timeout", "time_out", "hurry", "hurrup", "disablesave",
        "disablelight", "ballsave", "ball_save", "tick", "secs", "countdown", "window" };
    static readonly string[] NotTimer = { "pause", "pausing", "store", "select", "choice", "eject", "kick", "search",
        "release", "name", "attract", "burnin", "music", "voice", "video" };
    public static bool TimerLike(string name) {
        var n = (name ?? "").ToLowerInvariant();
        if (n.Length == 0 || NotTimer.Any(w => n.Contains(w))) return false;
        return TimerWords.Any(w => n.Contains(w));
    }
}

// PAD-2372: the practice menu laid out as title.cfg's practice_row lines say: folders, order, names, what is left off.
// pinball_decryptor/core/practice_layout.py is the reference; tools/jjp_emu/padlayout.h is the same walk in C.
public class PadMenu {
    class Row { public int Depth; public bool Hide; public string Kind, Id, Name; }
    class Item { public string Kind, Id, Label; public int Parent = -1, Ref = -1; public bool Used, Shown; }
    const int Rows = 128, Deep = 4;
    readonly List<Row> rows = new List<Row>();
    readonly List<Item> cands = new List<Item>();
    List<Item> items = new List<Item>();
    int open = -1;
    public int Sel;
    public string Normal = "NORMAL GAME", Title = "PRACTICE";

    // "<depth> [hide] <folder|mode|type|game|games> [id] [| name]"
    public bool AddRow(string v) {
        int bar = v.IndexOf('|');
        string name = bar < 0 ? "" : v.Substring(bar + 1).Trim();
        var w = new List<string>((bar < 0 ? v : v.Substring(0, bar)).Split(new[] { ' ', '\t' }, StringSplitOptions.RemoveEmptyEntries));
        if (rows.Count >= Rows || w.Count < 2 || w[0].Length != 1 || w[0][0] < '0' || w[0][0] > '0' + Deep) return false;
        var r = new Row { Depth = w[0][0] - '0', Name = name.Length > 31 ? name.Substring(0, 31) : name };
        w.RemoveAt(0);
        if (w[0].ToLowerInvariant() == "hide") { r.Hide = true; w.RemoveAt(0); }
        if (w.Count == 0) return false;
        r.Kind = w[0].ToLowerInvariant();
        if (Array.IndexOf(new[] { "folder", "mode", "type", "game", "games" }, r.Kind) < 0) return false;
        w.RemoveAt(0);
        r.Id = string.Join(" ", w.ToArray());
        if (r.Id.Length == 0 && r.Kind != "folder" && r.Kind != "games") return false;
        rows.Add(r);
        return true;
    }

    public void Clear() { cands.Clear(); items.Clear(); open = -1; Sel = 0; }
    public void Offer(string kind, int refer, string id, string label) {
        cands.Add(new Item { Kind = kind, Ref = refer, Id = id, Label = label });
    }

    void Add(List<Item> to, Item c, string label, int parent) {
        c.Used = true;
        to.Add(new Item { Kind = c.Kind, Ref = c.Ref, Id = c.Id, Label = label, Parent = parent, Shown = true });
    }

    public void Build() {
        var found = new Dictionary<Row, Item>();
        foreach (var c in cands) c.Used = false;
        foreach (var r in rows) {                                  // a mode a row names is that row's, whatever a group says
            if (r.Kind == "folder" || r.Kind == "games") continue;
            foreach (var c in cands)
                if (!c.Used && c.Kind == r.Kind && string.Equals(c.Id, r.Id, StringComparison.OrdinalIgnoreCase)) { c.Used = true; found[r] = c; break; }
        }
        var all = new List<Item>();
        var at = new int[Deep + 2];
        int can = 0;
        foreach (var r in rows) {
            if (r.Hide) {
                if (r.Kind == "games") foreach (var c in cands) if (c.Kind == "game") c.Used = true;
                continue;
            }
            bool group = r.Kind == "folder" || r.Kind == "games";
            if (!group && !found.ContainsKey(r)) continue;         // its mode is not on this machine
            int depth = Math.Min(r.Depth, can), parent = depth > 0 ? at[depth - 1] : -1;
            can = depth;
            if (r.Kind == "folder") {
                at[depth] = all.Count;
                can = Math.Min(depth + 1, Deep);
                all.Add(new Item { Kind = "folder", Label = r.Name.Length > 0 ? r.Name : "FOLDER", Parent = parent });
            } else if (r.Kind == "games") {
                foreach (var c in cands) if (c.Kind == "game" && !c.Used) Add(all, c, c.Label, parent);
            } else Add(all, found[r], r.Name.Length > 0 ? r.Name : found[r].Label, parent);
        }
        foreach (var c in cands) if (!c.Used) Add(all, c, c.Label, -1);
        for (int n = all.Count - 1; n >= 0; n--) if (all[n].Shown && all[n].Parent >= 0) all[all[n].Parent].Shown = true;
        var place = new int[all.Count];
        items = new List<Item>();
        for (int n = 0; n < all.Count; n++) {
            if (!all[n].Shown) continue;
            place[n] = items.Count;
            if (all[n].Parent >= 0) all[n].Parent = place[all[n].Parent];
            items.Add(all[n]);
        }
        open = -1; Sel = 0;
    }

    List<int> Page() {
        var p = new List<int>();
        for (int n = 0; n < items.Count; n++) if (items[n].Parent == open) p.Add(n);
        return p;
    }
    int Here() { var p = Page(); return Sel > 0 && Sel <= p.Count ? p[Sel - 1] : -1; }
    public int Count { get { return Page().Count + 1; } }         // the page's lines, the normal game's (or BACK) with them
    public bool Folders { get { foreach (var i in items) if (i.Kind == "folder") return true; return false; } }
    public string Heading { get { return open < 0 ? Title : items[open].Label; } }
    public string Label(int line) {
        var p = Page();
        if (line <= 0 || line > p.Count) return open < 0 ? Normal : "< BACK";
        var i = items[p[line - 1]];
        return i.Kind == "folder" ? i.Label + " >" : i.Label;
    }
    public void Move(int step) { int n = Count; Sel = (Sel + step + n) % n; }
    // both flippers: into a folder, or back out of one
    public void Both() {
        int h = Here();
        if (h >= 0 && items[h].Kind == "folder") { open = h; Sel = 1; }
        else if (open >= 0) { int was = open; open = items[open].Parent; Sel = Page().IndexOf(was) + 1; }
    }
    // what Start plays: Offer's number, or -1 for a normal game
    public int Pick { get { int h = Here(); return h >= 0 && items[h].Kind != "folder" ? items[h].Ref : -1; } }
    public void Goto(int refer) {
        for (int n = 0; n < items.Count; n++)
            if (items[n].Kind != "folder" && items[n].Ref == refer) { open = items[n].Parent; Sel = Page().IndexOf(n) + 1; return; }
        open = -1; Sel = 0;
    }
}

public static class Practice {
    public const float MenuHold = 1.5f, EndQuiet = 1.5f, StartWait = 5f, AgainAfter = 4f;
    public static CMode Game;                         // the practice game's pick, kept until the menu is back
    static bool open, opening, chord, lWas, rWas, flipOff, started;
    static float heldAt = -1f, last, againAt = -1f, ballAt = -1f, endAt = -1f, flipAt, offAt;
    static int shownLeft;
    static float idle = 30f;                          // title.cfg practice_count
    static CMode again;
    static int armed = -1;                            // Items' number, -1 for a normal game
    static PadMenu menu;                              // PAD-2372
    static Panel panel;

    public static bool IsOpen { get { return open; } }
    static bool On { get { return PadLevels.PrOn && PadLevels.PrEn == 1 && PadPage.IsReady; } }
    static bool Menu { get { return On || (PadPage.IsReady && Types.All.Any(m => Boards.Hold(m.Name) == null)); } }
    // the mode that is the whole game: the practice pick, or a game type with game_over (PAD-2367)
    static CMode Plays { get { return Game ?? (Types.Over ? Types.Game : null); } }
    // ... once its flippers are off: a ball left in the shooter lane is launched, so it can drain
    public static CMode Draining { get { return flipOff ? Plays : null; } }
    public static bool DrainingOwn { get { return flipOff && IsOwn(Plays); } }
    static List<CMode> Picks(PadRuntime r) { return r.All.Where(m => !m.Challenge).ToList(); }
    static string Label(CMode m) { return (m.Get("title", m.Name) ?? m.Name).ToUpperInvariant(); }
    static string Name() { return menu.Label(menu.Sel); }
    static string TitleKey(string k, string def) { string v; return PadRuntime.TitleKeys.TryGetValue(k, out v) && v.Trim().Length > 0 ? v.Trim() : def; }

    // what the menu can start: the game types (PAD-2367), then practice on each mode.  A line's number is its place here
    // (then, PAD-2747, the modes of the game's own)
    static List<CMode> Items(PadRuntime r) { return On ? Types.All.Concat(Picks(r)).Concat(Own(r)).ToList() : Types.All.ToList(); }

    // PAD-2747: title.cfg's practice_game = <id> | <NAME>: the game's own modes, which own_*.cs starts the game's way
    public const float OwnWait = 25f, OwnLane = 30f;      // seconds for its intro, and for a ball that no switch saw leave the lane
    static List<CMode> own;
    static float ownAt = -1f;
    static bool IsOwn(CMode m) { return own != null && own.Contains(m); }
    static List<CMode> Own(PadRuntime r) {
        if (own != null) return own;
        own = new List<CMode>();
        var ours = new HashSet<string>(Picks(r).Select(Label));
        foreach (var row in TitleKey("practice_game", "").Split('\n')) {
            int bar = row.IndexOf('|');
            if (bar < 1) continue;
            string id = row.Substring(0, bar).Trim(), name = row.Substring(bar + 1).Trim();
            bool has = false;
            try { has = OwnModes.Has(id); } catch (Exception) { }
            if (!has) Loader.Log("practice: the game has no " + id);
            else if (!ours.Contains(name.ToUpperInvariant())) own.Add(new CMode { File = id, Name = name, Title = name });
        }
        return own;
    }

    // whether the game's own mode has had its start
    static bool OwnPlay(PadRuntime r, CMode m, float now) {
        bool on = false;
        try { on = OwnModes.Running(m.File); } catch (Exception) { }
        if (ownAt < 0f) {
            if (!r.ValidSeen && now - ballAt < OwnLane) { flipAt = now; return false; }      // in the lane: the auto quit has not begun
            Loader.Log("practice: " + m.Name + " of the game's own is started (" + (r.ValidSeen ? "the ball is on the playfield" : (int)OwnLane + " s in the lane") + ")");
            try { if (!on) OwnModes.Start(m.File); } catch (Exception e) { Loader.Log("practice: " + m.Name + " FAILED: " + e); }
            ownAt = flipAt = now;
        }
        if (on != m.Running) {
            m.Running = on;
            Loader.Log("practice: " + m.Name + " of the game's own " + (on ? "RUNS" : "ENDED"));
        }
        if (!on && !started) flipAt = now;      // its intro plays: the auto quit has not begun
        return true;
    }
    // Items' number the menu is on, -1 for a normal game
    static int Picked { get { return menu == null ? -1 : menu.Pick; } }

    static void LayOut(PadRuntime r) {
        if (menu == null) {
            menu = new PadMenu { Title = TitleKey("practice_title", Types.Any ? Types.Heading : "PRACTICE"),
                                 Normal = TitleKey("practice_normal", Types.Any ? Types.Normal : "NORMAL GAME") };
            foreach (var row in TitleKey("practice_row", "").Split('\n'))
                if (row.Trim().Length > 0 && !menu.AddRow(row)) Loader.Log("title.cfg: practice_row = " + row + ": not used");
            int s;
            if (int.TryParse(TitleKey("practice_count", ""), out s)) idle = Mathf.Clamp(s, 10, 120);
        }
        menu.Clear();
        var p = Items(r);
        for (int i = 0; i < p.Count; i++) {
            string type = p[i].Get("game_type", "").Trim();
            if (i < Types.All.Count) { if (Boards.Hold(p[i].Name) == null) menu.Offer("type", i, type, type); }      // PAD-2629
            else if (IsOwn(p[i])) menu.Offer("game", i, p[i].Name, (Types.Any ? "PRACTICE: " : "") + Label(p[i]));      // PAD-2747
            else menu.Offer("mode", i, p[i].File.Substring(0, p[i].File.Length - 5), (Types.Any ? "PRACTICE: " : "") + Label(p[i]));
        }
        menu.Build();
    }

    // once a frame, after the settings page
    public static void Tick(PadRuntime r) {
        float now = PadTime.Now;
        bool l = PadPage.IsReady && Glue.SwitchHeld(PadPage.LeftSw), rt = PadPage.IsReady && Glue.SwitchHeld(PadPage.RightSw);
        bool lEdge = l != lWas, rEdge = rt != rWas;
        lWas = l; rWas = rt;
        if (Plays != null && !PadRuntime.Attract) { Play(r, now, lEdge || rEdge); return; }
        if (!Menu) { if (open) Close("Practice Mode is Off"); return; }
        if (PadPage.IsOpen || !PadRuntime.Attract || PadVideo.Any() || Types.Entering) {
            if (open) {
                if (!PadRuntime.Attract) armed = Picked;       // the game's start may come before its message
                Close(PadPage.IsOpen ? "the settings page opened" : !PadRuntime.Attract ? "a game started" : "a video");
            }
            heldAt = -1f;
            return;
        }
        if (againAt > 0f && now >= againAt) {
            againAt = -1f; Game = null;
            Open(r, again, "the practice game is over - Start plays it again");
            return;
        }
        if (!open) {
            if (l && rt) {
                if (heldAt < 0f) heldAt = now;
                else if (now - heldAt >= MenuHold) { heldAt = -1f; opening = true; Open(r, null, "both flippers held"); }
            } else heldAt = -1f;
            return;
        }
        if (l && rt) chord = true;
        if (lEdge || rEdge) last = now;
        if ((lEdge && !l) || (rEdge && !rt)) {             // a release
            if (chord || opening) {
                if (!l && !rt) {
                    bool folder = !opening && menu.Folders;        // both let go: into a folder, or back out of one
                    opening = chord = false;
                    if (folder) {
                        menu.Both();
                        Loader.Log("practice: both flippers: " + menu.Heading + ", on " + Name());
                        Draw(r);
                    }
                }
            } else {
                menu.Move(rEdge && !rt ? 1 : -1);
                Loader.Log("practice: " + Name());
                Draw(r);
            }
        }
        if (now - last >= idle && !l && !rt) { menu.Sel = 0; Close((int)idle + " s with no press"); }
        else if (Left(now) != shownLeft) Draw(r);
    }

    static int Left(float now) { return Math.Max(0, Mathf.CeilToInt(idle - (now - last))); }

    // on: the practice mode to open on, null for the first line
    static void Open(PadRuntime r, CMode on, string why) {
        LayOut(r);
        int i = on == null || !On ? -1 : Items(r).IndexOf(on);
        if (i >= 0) menu.Goto(i);
        open = true; last = PadTime.Now; armed = -1;
        Loader.Log("practice: menu OPEN (" + why + "), " + Items(r).Count(m => !IsOwn(m)) + " of ours, " + Items(r).Count(IsOwn) + " of the game's: " + Name());
        Types.Under(true);
        Draw(r);
    }

    static void Close(string why) {
        open = chord = opening = false;
        try { if (panel != null) panel.Show(false); } catch (Exception) { }
        Types.Under(false);
        Loader.Log("practice: menu closed (" + why + ")");
    }

    static void Draw(PadRuntime r) {
        try {
            if (panel == null) panel = new Panel();
            var st = Types.Any ? Types.Look() : PadPage.Style;
            st.Title = menu.Heading + "  (" + (menu.Sel + 1) + " of " + menu.Count + ")";
            shownLeft = Left(PadTime.Now);
            string hint = "FLIPPERS: CHOOSE" + (menu.Folders ? "   BOTH: OPEN" : "") + "   START: PLAY";
            if (Types.Any && (!menu.Folders || TitleKey("game_type_hint", "") != "")) hint = Types.Hint;
            panel.Page(st, Name(), hint == "" ? "" : hint + "   " + shownLeft);
        } catch (Exception e) { Loader.Log("practice: drawing failed: " + e); }
    }

    // the game's start: a practice game when the menu was on a mode
    public static void GameStart(PadRuntime r) {
        int pick = open ? Picked : armed;
        armed = -1; againAt = -1f; Game = null;
        flipOff = started = false; ballAt = endAt = -1f;
        CMode type = null;
        var p = Items(r);
        if (Menu && pick >= 0 && pick < p.Count) { if (pick < Types.All.Count) type = p[pick]; else Game = p[pick]; }
        if (open) Close(Game != null ? "a practice game" : type != null ? "a game type" : "a normal game");
        Types.GameStart(type);                   // PAD-2367
        if (Game != null) Loader.Log("practice: \"" + Label(Game) + "\" picked - each ball plays it and is the player's last");
    }

    public static void BallStart(PadRuntime r) {
        Types.BallStart(r);                      // PAD-2367
        if (Plays == null) return;
        if (Types.Over) Types.NoExtra();
        ballAt = flipAt = PadTime.Now; endAt = ownAt = -1f; started = false;
        string lb;
        try { lb = Glue.LastBall() ?? "no player"; } catch (Exception e) { lb = "FAILED: " + e.Message; }
        Loader.Log("practice: the player's last ball (" + lb + ")");
        if (IsOwn(Plays)) Plays.Running = false;             // PAD-2747: it starts on the playfield
        else if (!Plays.Running) r.StartMode(Plays);
        if (Game != null && PadLevels.PrSave > 0) Loader.Log("practice: ball save " + PadLevels.PrSave + " s: " + Glue.BallSave(PadLevels.PrSave, 1));
    }

    static void Play(PadRuntime r, float now, bool edge) {
        if (edge) flipAt = now;
        if (ballAt < 0f) return;
        bool owns = IsOwn(Plays);
        if (flipOff) {
            if (owns && now - offAt >= 0.5f) {                // the game's mode may put them on again, or save the ball again
                offAt = now;
                try { Glue.FlippersOff(); OwnModes.SaveOff(); } catch (Exception) { }
            }
            return;
        }
        if (owns && !OwnPlay(r, Plays, now)) return;
        if (Plays.Running) { started = true; if (owns) endAt = -1f; }      // one in two parts: the next one began
        if (endAt < 0f && ((started && !Plays.Running) || (!started && (owns ? now - ownAt >= OwnWait : now - ballAt >= StartWait)))) {
            endAt = now;
            Loader.Log("practice: " + Label(Plays) + (started ? " is over" : " did not start") + " - flippers off in " + EndQuiet + " s");
        }
        string why = null;
        if (endAt > 0f && now - endAt >= EndQuiet) why = "the mode is over";
        else if (Game != null && PadLevels.PrQuit > 0 && now - flipAt >= PadLevels.PrQuit) why = "no flipper for " + PadLevels.PrQuit + " s";
        if (why == null) return;
        flipOff = true; offAt = now;
        try { Glue.FlippersOff(); } catch (Exception e) { Loader.Log("practice: flippers off FAILED: " + e.Message); }
        if (Types.Over) {
            Types.NoExtra();
            try { Glue.BallSaveOff(0); } catch (Exception e) { Loader.Log("game type: ball save off: " + e.Message); }
        }
        Loader.Log("practice: " + why + " - flippers off, the ball drains and the game ends");
    }

    public static void BallEnd() {
        ballAt = -1f;
        if (!flipOff) return;
        flipOff = false;
        try { Glue.FlippersOn(); } catch (Exception) { }
    }

    // after the feed's game end (it posts nothing while Game is set)
    public static void GameEnd() {
        if (Plays != null) {
            BallEnd();
            try { Glue.LastBallUndo(); } catch (Exception) { }
        }
        Types.GameEnd();                         // PAD-2367: the places made
        if (Game == null) return;
        Loader.Log("practice: the practice game is over (not posted)");
        again = Game;
        againAt = PadTime.Now + AgainAfter;
    }
}

// PAD-2136: the owner's pictures, clips and text cards, a round of them in the game's attract.
// tools/jjp_emu/jjp_attract.c is the reference; every runtime plays them the same way.  title.cfg:
//   attract_item = <picture or clip of the mode folder> [seconds]   (a picture 6 s, a clip to its end)
//   attract_item = text [seconds] <line>|<line>                      (up to 6 lines, 6 s)
//   attract_every = <seconds>                                        (the game's own attract between rounds, 60)
// Up to 16 items, in order, full screen on black over the game's attract.  A flipper button, a game, a video mode
// or the settings page takes the one up down.  The titles tell the runtime nothing of their service menu, so a
// press of a coin-door button takes it down too and the round waits 5 minutes after the last one.
public static class PadAttract {
    const int Max = 16, Lines = 6, LineChars = 63;
    const float DoorWait = 300f;
    class Item { public int Kind; public string File = ""; public string[] Text = new string[0]; public float Secs; public bool Bad; public int Week = -1; public Texture2D Tex; }
    static readonly List<Item> items = new List<Item>();
    static readonly List<int> door = new List<int>();
    static readonly HashSet<int> doorDown = new HashSet<int>();
    static float every = 60f, nextAt, until, doorAt = -1e9f;
    // the wall clock: PadTime.Now ran seconds ahead in a few frames while Halloween's attract loaded (PAD-2136 rig)
    static readonly long born = DateTime.UtcNow.Ticks;
    static float Wall() { return (float)((DateTime.UtcNow.Ticks - born) / 1e7); }
    static bool inside, ended, lWas, rWas;
    static int cur = -1, left = -1, right = -1;
    static string font = "", colour = "ffffff", dir = "";
    static GameObject root;

    public static bool Up { get { return cur >= 0; } }
    public static void Drop(string why) { if (cur >= 0) Stop(why); }      // PAD-2367

    static string Get(Dictionary<string, string> d, string k, string def) { string v; return d.TryGetValue(k, out v) && v.Length > 0 ? v : def; }

    public static void Ready(Dictionary<string, string> title, string d) {
        dir = d;
        string ev = Get(title, "attract_every", "").Trim();
        int e;
        every = ev.Length == 0 ? 60f : Mathf.Clamp(int.TryParse(ev, out e) ? e : 5, 5, 3600);
        font = Get(title, "font_title", "");
        colour = Get(title, "title_color", "ffffff");
        foreach (var raw in Get(title, "attract_item", "").Split('\n')) {
            string v = raw.Trim();
            if (v.Length == 0) continue;
            if (items.Count >= Max) { Loader.Log("title.cfg: more than " + Max + " attract_item lines; " + v + " left out"); continue; }
            int sp = v.IndexOf(' ');
            string w = sp < 0 ? v : v.Substring(0, sp), rest = sp < 0 ? "" : v.Substring(sp + 1).Trim();
            var it = new Item();
            if (w == "text") {
                int sp2 = rest.IndexOf(' '), secs = 0;
                string first = sp2 < 0 ? rest : rest.Substring(0, sp2);
                if (first.Length > 0 && first.All(char.IsDigit) && int.TryParse(first, out secs))
                    rest = sp2 < 0 ? "" : rest.Substring(sp2 + 1).Trim();
                else secs = 0;
                if (rest.Length == 0) { Loader.Log("title.cfg: attract_item text with no words: left out"); continue; }
                it.Kind = 2;
                it.Secs = secs > 0 ? secs : 6f;
                it.Text = rest.Split('|').Take(Lines).Select(x => { x = x.Trim(); return x.Length > LineChars ? x.Substring(0, LineChars) : x; }).ToArray();
            } else {
                it.File = w;
                it.Kind = Path.GetExtension(w).ToLowerInvariant() == ".webm" ? 1 : 0;
                float s = 0f;
                if (rest.Length > 0) float.TryParse(rest, NumberStyles.Float, CultureInfo.InvariantCulture, out s);
                it.Secs = Math.Max(0f, s);
                if (it.Kind == 0 && it.Secs <= 0f) it.Secs = 6f;
                string p = Path.Combine(dir, w);
                if (!System.IO.File.Exists(p)) { it.Bad = true; Loader.Log("attract item " + (items.Count + 1) + ": no " + w + " in the mode folder; left out"); }
                else if (it.Kind == 0) {
                    var tex = new Texture2D(2, 2);
                    if (ImageConversion.LoadImage(tex, System.IO.File.ReadAllBytes(p))) {
                        it.Tex = tex;
                        Loader.Log("attract item " + (items.Count + 1) + ": picture " + w + " " + tex.width + "x" + tex.height);
                    } else { it.Bad = true; Loader.Log("attract item " + (items.Count + 1) + ": picture " + w + " could not be read (png or jpg); left out"); }
                }
            }
            items.Add(it);
        }
        for (int k = 0; k < Boards.Cards; k++) items.Add(new Item { Kind = 2, Secs = 8f, Week = k });     // PAD-2629: its words as it comes up
        if (items.Count == 0) return;
        left = PadPage.Flipper("left"); right = PadPage.Flipper("right");
        foreach (var sw in Glue.Switches()) {
            string low = ((sw.Sym ?? "") + " " + (sw.Label ?? "")).ToLowerInvariant();
            if (sw.Num == left || sw.Num == right || low.Contains("flipper")) continue;
            if (new[] { "service", "menu", "enter", "select", "volume", "door", "exit" }.Any(x => low.Contains(x))) door.Add(sw.Num);
        }
        Loader.Log("attract items: " + items.Count + ", a round every " + (int)every + " s of the game's attract" +
            (left >= 0 || right >= 0 ? "; a flipper button takes one down" : "") + "; " + door.Count + " coin-door button(s) hold it off " + (int)DoorWait + " s");
    }

    static void Stop(string why) {
        if (cur < 0) return;
        Loader.Log("attract item " + (cur + 1) + " down: " + why);
        if (root != null) UnityEngine.Object.Destroy(root);
        root = null;
        cur = -1;
    }

    static RectTransform Child(string n, Vector2 lo, Vector2 hi) {
        var g = new GameObject(n);
        g.transform.SetParent(root.transform, false);
        var rt = g.AddComponent<RectTransform>();
        rt.anchorMin = lo; rt.anchorMax = hi;
        rt.offsetMin = rt.offsetMax = Vector2.zero;
        return rt;
    }

    static bool Begin(int i, float t) {
        var it = items[i];
        if (it.Bad) return false;
        if (it.Week >= 0 && (it.Text = Boards.Card(it.Week)).Length == 0) return false;
        root = new GameObject("PadAttractItem");
        UnityEngine.Object.DontDestroyOnLoad(root);
        var c = root.AddComponent<Canvas>();
        c.renderMode = RenderMode.ScreenSpaceOverlay;
        c.sortingOrder = 29998;                      // over the game's attract, under a mode's picture and the panel
        var sc = root.AddComponent<CanvasScaler>();
        sc.uiScaleMode = CanvasScaler.ScaleMode.ScaleWithScreenSize;
        sc.referenceResolution = new Vector2(1920, 1080);
        Child("black", Vector2.zero, Vector2.one).gameObject.AddComponent<Image>().color = Color.black;   // the game's attract never shows through
        var full = new[] { 0, 0, 100, 100 };
        ended = false;
        if (it.Kind == 0) {
            var img = Child("picture", Vector2.zero, Vector2.one).gameObject.AddComponent<RawImage>();
            img.texture = it.Tex;
            Files.Place(img.rectTransform, full, it.Tex.width, it.Tex.height);
        } else if (it.Kind == 1) {
            var g = Child("clip", Vector2.zero, Vector2.one).gameObject;
            var img = g.AddComponent<RawImage>();
            var vp = g.AddComponent<VideoPlayer>();
            vp.playOnAwake = false;
            vp.source = VideoSource.Url;
            vp.url = "file://" + Path.Combine(dir, it.File);
            vp.isLooping = false;
            vp.audioOutputMode = VideoAudioOutputMode.None;      // silent
            vp.renderMode = VideoRenderMode.RenderTexture;
            img.color = new Color(0, 0, 0, 0);
            Files.Place(img.rectTransform, full, 16, 9);
            vp.prepareCompleted += p => {
                var rt = new RenderTexture((int)Math.Max(16, p.width), (int)Math.Max(16, p.height), 0);
                p.targetTexture = rt;
                img.texture = rt;
                img.color = Color.white;
                Files.Place(img.rectTransform, full, p.width, p.height);
                p.Play();
            };
            vp.loopPointReached += p => ended = true;
            int n = i;
            vp.errorReceived += (p, e) => { Loader.Log("attract item " + (n + 1) + ": clip " + items[n].File + ": " + e + "; left out"); items[n].Bad = true; ended = true; };
            vp.Prepare();
        } else {
            int n = it.Text.Length;
            float lh = 0.8f / Math.Max(3, n), y0 = (1f - lh * n) / 2f;
            var f = Port.Font(font);
            for (int k = 0; k < n; k++) {
                float top = y0 + k * lh + lh * 0.12f, bottom = top + lh * 0.76f;
                var tm = Child("line" + k, new Vector2(0.06f, 1f - bottom), new Vector2(0.94f, 1f - top)).gameObject.AddComponent<TMPro.TextMeshProUGUI>();
                if (f != null) tm.font = f;
                tm.color = Panel.Colour(colour);
                tm.alignment = TMPro.TextAlignmentOptions.Center;
                tm.enableAutoSizing = true;
                tm.fontSizeMin = 10;
                tm.fontSizeMax = 300;
                tm.enableWordWrapping = false;
                tm.text = "<noparse>" + it.Text[k] + "</noparse>";
            }
        }
        cur = i;
        until = t + (it.Secs > 0f ? it.Secs : 600f);      // a clip with no seconds: its end, at most 10 min
        Loader.Log("attract item " + (i + 1) + " up: " + (it.Kind == 2 ? "text card " + it.Text[0] : it.File) + " for " +
            (it.Secs > 0f ? "its seconds" : "its length"));
        return true;
    }

    // once a frame
    public static void Tick() {
        if (items.Count == 0) return;
        float t = Wall();
        bool l = left >= 0 && Glue.SwitchHeld(left), r = right >= 0 && Glue.SwitchHeld(right);
        bool press = (l && !lWas) || (r && !rWas);
        lWas = l; rWas = r;
        foreach (int d in door) {
            bool h = Glue.SwitchHeld(d);
            if (h && doorDown.Add(d)) {
                if (t - doorAt >= DoorWait) Loader.Log("attract items: " + Glue.SwitchName(d) + " pressed; they wait " + (int)DoorWait + " s");
                doorAt = t;
            } else if (!h) doorDown.Remove(d);
        }
        bool doorNow = t - doorAt < DoorWait;
        if (!PadRuntime.Attract || PadVideo.Any() || PadPage.IsOpen || doorNow) {
            if (cur >= 0) Stop(PadPage.IsOpen ? "the settings page opened" : doorNow ? "a coin-door button" :
                PadVideo.Any() ? "a video mode started" : "the game left attract");
            inside = false;
            return;
        }
        if (!inside) { inside = true; nextAt = t + every; }
        if (cur >= 0 && press) { Stop("a flipper button"); nextAt = t + every; return; }
        if (cur >= 0) {
            if (t < until && !(items[cur].Kind == 1 && ended)) return;
            int next = cur + 1;
            Stop(items[cur].Kind == 1 && ended ? "the clip ended" : "its time");
            for (; next < items.Count; next++) if (Begin(next, t)) return;
            nextAt = t + every;
            return;
        }
        if (Practice.IsOpen || Types.Up) { nextAt = Math.Max(nextAt, t + 5f); return; }     // PAD-2367
        if (t < nextAt || Coop.Up || Photos.Up) return;          // PAD-2137: co-op's result and records first; PAD-2466
        for (int i = 0; i < items.Count; i++) if (Begin(i, t)) return;
        nextAt = t + every;
    }
}

// A mode's own files (PAD-1424): sounds and music through Unity's own audio loader on sources of
// ours (the game's voice mixer group; its music sources muted while the mode's music plays), the
// picture and the video (VideoPlayer from the file: VP8 webm on Linux) on a canvas just under the
// panel, each fitted in its box.
public static class Files {
    static readonly Dictionary<string, AudioClip> clips = new Dictionary<string, AudioClip>();
    static readonly List<KeyValuePair<UnityWebRequest, Action<AudioClip>>> loading =
        new List<KeyValuePair<UnityWebRequest, Action<AudioClip>>>();
    static readonly Dictionary<string, List<Action<AudioClip>>> waiting = new Dictionary<string, List<Action<AudioClip>>>();
    static GameObject root;
    static AudioSource fx, music;
    static Canvas canvas;
    static List<AudioSource> muted = new List<AudioSource>();

    public static bool IsSound(string v) {
        string e = Path.GetExtension(v ?? "").ToLowerInvariant();
        return e == ".ogg" || e == ".wav";
    }

    static string PathOf(PadRuntime r, string name) { return Path.Combine(r.Dir, name); }

    static void Root() {
        if (root != null) return;
        root = new GameObject("PadModesFiles");
        UnityEngine.Object.DontDestroyOnLoad(root);
        fx = root.AddComponent<AudioSource>();
        music = root.AddComponent<AudioSource>();
        fx.playOnAwake = music.playOnAwake = false;
        fx.spatialBlend = music.spatialBlend = 0f;
    }

    // the clip, loaded once (UnityWebRequestMultimedia, polled each frame), then *then* with it
    public static void Clip(PadRuntime r, string name, Action<AudioClip> then) {
        AudioClip c;
        if (clips.TryGetValue(name, out c)) { then(c); return; }
        List<Action<AudioClip>> w;
        if (waiting.TryGetValue(name, out w)) { w.Add(then); return; }
        waiting[name] = new List<Action<AudioClip>> { then };
        string path = PathOf(r, name);
        string ext = Path.GetExtension(name).ToLowerInvariant();
        var type = ext == ".wav" ? AudioType.WAV : ext == ".mp3" ? AudioType.MPEG : AudioType.OGGVORBIS;   // mp3: PAD-2134
        var req = UnityWebRequestMultimedia.GetAudioClip("file://" + path, type);
        req.SendWebRequest();
        loading.Add(new KeyValuePair<UnityWebRequest, Action<AudioClip>>(req, got => {
            clips[name] = got;
            foreach (var a in waiting[name]) a(got);
            waiting.Remove(name);
        }));
    }

    public static void Poll() {
        EndClipTick();                            // PAD-2492
        for (int i = loading.Count - 1; i >= 0; i--) {
            var req = loading[i].Key;
            if (!req.isDone) continue;
            var then = loading[i].Value;
            loading.RemoveAt(i);
            AudioClip c = null;
            try { c = DownloadHandlerAudioClip.GetContent(req); } catch (Exception e) { Loader.Log("audio file: " + e.Message); }
            if (c == null || c.length <= 0f) { Loader.Log("audio file " + req.url + " could not be read: " + req.error); c = null; }
            else Loader.Log("audio file " + req.url + " read (" + c.length.ToString("0.00") + " s)");
            req.Dispose();
            try { then(c); } catch (Exception e) { Loader.Log("audio file: " + e.Message); }
        }
        if (muted.Count > 0) foreach (var s in muted) if (s != null && !s.mute) s.mute = true;
    }

    public static void PlaySound(PadRuntime r, CMode m, string key, string name) {
        Root();
        // sound_channel music: at the game's music level and mixer group; the others at its voice level
        bool asMusic = m.Get("sound_channel", "fanfare") == "music";
        Clip(r, name, c => {
            if (c == null) return;
            var vc = asMusic ? Glue.MusicSources().FirstOrDefault(x => x != null) : Glue.VoiceChannel();
            if (vc != null) fx.outputAudioMixerGroup = vc.outputAudioMixerGroup;
            fx.PlayOneShot(c, vc != null ? Math.Max(vc.volume, 0.2f) : 1f);
            Loader.Log(m.Name + ": " + key + " " + name + " (a file of the mode's own) playing at the game's " +
                (asMusic ? "music" : "voice") + " level");
        });
    }

    static float musicVolume = 1f, musicLevel = 1f;       // PAD-2367: the level it started at, and its dip under a callout
    public static void MusicLevel(float level) { musicLevel = level; if (music != null) music.volume = musicVolume * level; }

    public static void Music(PadRuntime r, CMode m, bool on) {
        string name = m.Get("music", "");
        if (name.Length == 0) return;
        Root();
        if (on) {
            m.MusicOn = true;
            Clip(r, name, c => {
                if (c == null || !m.MusicOn) return;
                var game = Glue.MusicSources().Where(s => s != null).ToList();
                if (game.Count > 0) { music.outputAudioMixerGroup = game[0].outputAudioMixerGroup; musicVolume = Math.Max(game.Max(s => s.volume), 0.2f); }
                music.volume = musicVolume * musicLevel;
                music.clip = c; music.loop = true; music.Play();
                muted = game;
                foreach (var s in game) s.mute = true;
                Loader.Log(m.Name + ": music " + name + " playing (looped); the game's " + game.Count + " music source(s) muted");
            });
            return;
        }
        if (!m.MusicOn) return;
        m.MusicOn = false;
        music.Stop();
        foreach (var s in muted) if (s != null) s.mute = false;
        muted = new List<AudioSource>();
        Loader.Log(m.Name + ": music " + name + " stopped, the game's own music back");
    }

    public static void Show(PadRuntime r, CMode m, bool on) {
        foreach (var g in m.Media) if (g != null) UnityEngine.Object.Destroy(g);
        if (m.Media.Count > 0) Loader.Log(m.Name + ": picture/video taken off the screen");
        m.Media.Clear();
        if (!on) return;
        string pic = m.Get("picture", ""), vid = m.Get("video", "");
        if (pic.Length == 0 && vid.Length == 0) return;
        float[] free;
        Transform on_ = Under(m, m.Media, out free);
        if (vid.Length > 0)
            m.Media.Add(Video(r, m, vid, Box(m.Get("video_at", "")), m.Get("video_loop", "yes") != "no", on_, free, null));
        if (pic.Length > 0) {
            var g = Picture(r, m, pic, Box(m.Get("picture_at", "")), "picture ", on_, free);
            if (g != null) m.Media.Add(g);
        }
    }

    // PAD-2492: the clip a mode plays once it has ended, until it is over, 30 s, or another of ours starts
    const float EndClipMax = 30f;
    static readonly List<GameObject> endClip = new List<GameObject>();
    static string endOf;
    static float endUntil;
    static bool endOver;
    public static void EndClip(PadRuntime r, CMode m) {
        string vid = m.Get("video_end", "");
        if (vid.Length == 0) return;
        EndClipOff("another one starts");
        float[] free;
        Transform on_ = Under(m, endClip, out free);
        endOver = false; endOf = m.Name; endUntil = PadTime.Now + EndClipMax;
        endClip.Add(Video(r, m, vid, Box(m.Get("video_end_at", m.Get("video_at", ""))), false, on_, free, () => endOver = true));
        Loader.Log(m.Name + ": video " + vid + " on the screen after its end");
    }

    public static void EndClipOff(string why) {
        if (endClip.Count == 0) return;
        foreach (var g in endClip) if (g != null) UnityEngine.Object.Destroy(g);
        endClip.Clear();
        Loader.Log(endOf + ": the clip after its end is off the screen (" + why + ")");
    }

    static void EndClipTick() {
        if (endClip.Count == 0) return;
        if (endOver) EndClipOff("it has played");
        else if (PadTime.Now >= endUntil) EndClipOff((int)EndClipMax + " s");
    }

    // PAD-2369: a clip block's clip or picture over everything of the mode's (null: off)
    static GameObject clipCanvas, clipOn;
    public static void ClipOver(PadRuntime r, CMode m, string file, bool loop, Action over) {
        if (clipOn != null) UnityEngine.Object.Destroy(clipOn);
        clipOn = null;
        if (file == null) return;
        if (clipCanvas == null) clipCanvas = Screen("PadModesClip", 30001);
        var full = new[] { 0, 0, 100, 100 };
        string e = Path.GetExtension(file).ToLowerInvariant();
        clipOn = e == ".png" || e == ".jpg" || e == ".jpeg" ? Picture(r, m, file, full, "clip ", clipCanvas.transform)
                                                            : Video(r, m, file, full, loop, clipCanvas.transform, null, over);
    }

    internal static GameObject Screen(string name, int order) {
        var go = new GameObject(name);
        UnityEngine.Object.DontDestroyOnLoad(go);
        var c = go.AddComponent<Canvas>();
        c.renderMode = RenderMode.ScreenSpaceOverlay;
        c.sortingOrder = order;
        var sc = go.AddComponent<CanvasScaler>();
        sc.uiScaleMode = CanvasScaler.ScaleMode.ScaleWithScreenSize;
        sc.referenceResolution = new Vector2(1920, 1080);
        return go;
    }

    // what a mode's picture and clip hang in: the screen, or all of it but the score's place (added to *into*)
    static Transform Under(CMode m, List<GameObject> into, out float[] free) {
        CanvasUp();
        free = null;
        Transform on_ = canvas.transform;
        if (m.Get("hud", "no").Trim().ToLowerInvariant() == "yes" && (free = Free(PadRuntime.TitleKeys)) != null) {
            on_ = Window(free);                                // PAD-2367: the game's score stays in sight
            into.Add(on_.gameObject);
            Loader.Log(m.Name + ": the game's score stays in sight, the picture and video keep to " +
                string.Join(" ", free.Select(x => x.ToString("0.#")).ToArray()) + " (hud)");
        }
        return on_;
    }

    static GameObject Video(PadRuntime r, CMode m, string vid, int[] box, bool loop, Transform on_, float[] free, Action over) {
        var g = new GameObject("video");
        g.transform.SetParent(on_, false);
        var img = g.AddComponent<RawImage>();
        var vp = g.AddComponent<VideoPlayer>();
        vp.playOnAwake = false;
        vp.source = VideoSource.Url;
        vp.url = "file://" + PathOf(r, vid);
        vp.isLooping = loop;
        vp.audioOutputMode = VideoAudioOutputMode.None;      // silent, as on JJP
        vp.renderMode = VideoRenderMode.RenderTexture;
        vp.prepareCompleted += p => {
            var rt = new RenderTexture((int)Math.Max(16, p.width), (int)Math.Max(16, p.height), 0);
            p.targetTexture = rt;
            img.texture = rt;
            Place(img.rectTransform, box, p.width, p.height, free);
            p.Play();
            Loader.Log(m.Name + ": video " + vid + " (" + p.width + "x" + p.height + ") playing at " + string.Join(" ", box.Select(x => x.ToString()).ToArray()));
        };
        vp.errorReceived += (p, e) => { Loader.Log(m.Name + ": video " + vid + ": " + e); if (over != null) over(); };
        if (over != null) vp.loopPointReached += p => over();
        Place(img.rectTransform, box, 16, 9, free);
        img.color = new Color(0, 0, 0, 0);
        vp.prepareCompleted += p => img.color = Color.white;
        vp.Prepare();
        return g;
    }

    static void CanvasUp() {
        if (canvas == null) {
            var go = new GameObject("PadModesMedia");
            UnityEngine.Object.DontDestroyOnLoad(go);
            canvas = go.AddComponent<Canvas>();
            canvas.renderMode = RenderMode.ScreenSpaceOverlay;
            canvas.sortingOrder = 29999;                 // under the panel (30000), over the game
            var sc = go.AddComponent<CanvasScaler>();
            sc.uiScaleMode = CanvasScaler.ScaleMode.ScaleWithScreenSize;
            sc.referenceResolution = new Vector2(1920, 1080);
        }
    }

    static GameObject Picture(PadRuntime r, CMode m, string pic, int[] box, string what, Transform on = null, float[] free = null) {
        var tex = new Texture2D(2, 2);
        byte[] bytes;
        try { bytes = File.ReadAllBytes(PathOf(r, pic)); }
        catch (Exception e) { Loader.Log(m.Name + ": " + what + pic + ": " + e.Message); return null; }
        if (!ImageConversion.LoadImage(tex, bytes)) { Loader.Log(m.Name + ": " + what + pic + " could not be read"); return null; }
        var g = new GameObject("picture");
        g.transform.SetParent(on ?? canvas.transform, false);
        var img = g.AddComponent<RawImage>();
        img.texture = tex;
        Place(img.rectTransform, box, tex.width, tex.height, free);
        Loader.Log(m.Name + ": " + what + pic + " (" + tex.width + "x" + tex.height + ") on the screen at " + string.Join(" ", box.Select(x => x.ToString()).ToArray()));
        return g;
    }

    // PAD-2367: the progress board's pictures, in their order (null: the board is taken off)
    static readonly List<GameObject> board = new List<GameObject>();
    public static void Board(PadRuntime r, CMode m, List<KeyValuePair<string, int[]>> pics) {
        foreach (var g in board) if (g != null) UnityEngine.Object.Destroy(g);
        if (board.Count > 0) Loader.Log("progress board taken off the screen");
        board.Clear();
        if (pics == null || pics.Count == 0) return;
        CanvasUp();
        foreach (var p in pics) {
            var g = Picture(r, m, p.Key, p.Value, "progress picture ");
            if (g != null) board.Add(g);
        }
    }

    internal static int[] Box(string v) {
        var w = (v ?? "").Split(new[] { ' ' }, StringSplitOptions.RemoveEmptyEntries).Select(x => { int n; return int.TryParse(x, out n) ? n : -1; }).ToArray();
        return w.Length == 4 && w.Min() >= 0 && w[2] > 0 && w[3] > 0 ? w : new[] { 0, 0, 100, 100 };
    }

    // PAD-2367: title.cfg hud_at (x y w h, percent; four more for a second place) -> the biggest part of the screen beside
    // the game's score; null = no hud_at
    static float[] Free(Dictionary<string, string> title) {
        string v;
        if (!title.TryGetValue("hud_at", out v)) return null;
        var at = new List<float>();
        foreach (var w in v.Split(new[] { ' ' }, StringSplitOptions.RemoveEmptyEntries)) {
            float f;
            if (float.TryParse(w, System.Globalization.NumberStyles.Float, System.Globalization.CultureInfo.InvariantCulture, out f)) at.Add(f);
        }
        if (at.Count == 0 || at.Count % 4 != 0) return null;
        var free = new[] { 0f, 0f, 100f, 100f };
        for (int i = 0; i < at.Count && free != null; i += 4) {
            if (at[i + 2] <= 0f || at[i + 3] <= 0f) return null;
            float l = free[0], t = free[1], r = l + free[2], b = t + free[3];
            float l2 = Math.Max(l, at[i]), t2 = Math.Max(t, at[i + 1]);
            float r2 = Math.Min(r, at[i] + at[i + 2]), b2 = Math.Min(b, at[i + 1] + at[i + 3]);
            if (l2 >= r2 || t2 >= b2) continue;            // this place is outside what is left already
            free = new[] {
                new[] { l, t, r - l, t2 - t }, new[] { l, b2, r - l, b - b2 },
                new[] { l, t, l2 - l, b - t }, new[] { r2, t, r - r2, b - t }
            }.Where(x => x[2] > 0f && x[3] > 0f).OrderByDescending(x => x[2] * x[3]).FirstOrDefault();
        }
        return free;
    }

    // a part of the screen nothing in it is drawn outside of
    static Transform Window(float[] a) {
        var g = new GameObject("beside the score");
        g.transform.SetParent(canvas.transform, false);
        var rt = g.AddComponent<RectTransform>();
        rt.anchorMin = rt.anchorMax = rt.pivot = new Vector2(0f, 1f);
        rt.sizeDelta = new Vector2(19.2f * a[2], 10.8f * a[3]);
        rt.anchoredPosition = new Vector2(19.2f * a[0], -10.8f * a[1]);
        g.AddComponent<RectMask2D>();
        return g.transform;
    }

    // fitted in the box (x y w h, percent of the screen), its shape kept, centred; `free`: it hangs in that Window
    internal static void Place(RectTransform rt, int[] b, double w, double h, float[] free = null) {
        float sw = 1920f, sh = 1080f;
        float bw = sw * b[2] / 100f, bh = sh * b[3] / 100f;
        float k = Math.Min(bw / (float)Math.Max(w, 1), bh / (float)Math.Max(h, 1));
        float nw = (float)w * k, nh = (float)h * k;
        float cx = sw * b[0] / 100f + bw / 2f, cy = sh * b[1] / 100f + bh / 2f;
        rt.anchorMin = rt.anchorMax = new Vector2(0f, 1f);
        rt.pivot = new Vector2(0.5f, 0.5f);
        rt.sizeDelta = new Vector2(nw, nh);
        rt.anchoredPosition = free == null ? new Vector2(cx, -cy) : new Vector2(cx - 19.2f * free[0], 10.8f * free[1] - cy);
    }
}

// A switch as the glue reports it: the game's symbol, its number, its label.
public struct Sw {
    public string Sym, Label;
    public int Num;
    public Sw(string sym, int num, string label) { Sym = sym; Num = num; Label = label; }
}

// The mode's panel: a canvas of ours over the game's screen (sorting order above the game's),
// the title, the mode's total and its time left, in the game's own TextMeshPro fonts.
// PAD-2369: a blocks mode's menu and gauge, over its clip: rebuilt only when what they show changes
public class BlocksOver {
    GameObject root;
    string shown = "";

    public void Tick(BPlayer b) {
        var v = b.MenuView();
        var g = b.Gauge;
        string key = v == null ? "" : v.Title + "\n" + v.Rgb + " " + v.Secs + "\n" + string.Join("\n", v.Rows.Select(x => (x.Value ? ">" : " ") + x.Key).ToArray());
        bool top = g != null && ((CMode)g.M).Get("panel", "middle") == "bottom";
        if (g != null) key += "\ngauge " + g.Lit + " " + g.Pips + " " + g.Rgb + " " + top;
        if (key == shown) return;
        shown = key;
        if (root == null) {
            if (key.Length == 0) return;
            root = Files.Screen("PadModesBlocks", 30002);
        }
        foreach (Transform t in root.transform) UnityEngine.Object.Destroy(t.gameObject);
        if (g != null) {
            float y = top ? 3f : 90f, step = 40f / g.Pips;
            Bar(29, y, 42, 7, new Color32(0, 0, 0, 200));
            for (int i = 0; i < g.Pips; i++) Bar(30 + step * i + step * 0.08f, y + 1.5f, step * 0.84f, 4, Rgb(i < g.Lit ? g.Rgb : 0x383838, 1));
        }
        if (v == null) return;
        const float lh = 11f;
        float h = lh * (v.Rows.Count + 1) + 4, y0 = Math.Max(0, (100 - h) / 2);
        Bar(20, y0, 60, h, new Color32(0, 0, 0, 235));
        Text(v.Title, 22, y0 + 2, 48, lh, new Color32(255, 255, 255, 255));
        Text(v.Secs.ToString(), 70, y0 + 2, 8, lh, Rgb(v.Rgb, 1));
        for (int i = 0; i < v.Rows.Count; i++) {
            float at = y0 + 2 + lh * (i + 1);
            if (v.Rows[i].Value) Bar(22, at + lh * 0.05f, 56, lh * 0.9f, Rgb(v.Rgb, 3));
            Text(v.Rows[i].Key, 24, at, 52, lh, v.Rows[i].Value ? Rgb(v.Rgb, 1) : new Color32(170, 170, 170, 255));
        }
    }

    static Color32 Rgb(int v, int part) { return new Color32((byte)((v >> 16 & 255) / part), (byte)((v >> 8 & 255) / part), (byte)((v & 255) / part), 255); }

    // a box in percent of the screen, from its top left
    GameObject Box(float x, float y, float w, float h) {
        var g = new GameObject("part");
        g.transform.SetParent(root.transform, false);
        var rt = g.AddComponent<RectTransform>();
        rt.anchorMin = new Vector2(x / 100f, 1f - (y + h) / 100f);
        rt.anchorMax = new Vector2((x + w) / 100f, 1f - y / 100f);
        rt.offsetMin = rt.offsetMax = Vector2.zero;
        return g;
    }

    void Bar(float x, float y, float w, float h, Color32 c) { Box(x, y, w, h).AddComponent<Image>().color = c; }

    void Text(string s, float x, float y, float w, float h, Color32 c) {
        var t = Box(x, y, w, h).AddComponent<TMPro.TextMeshProUGUI>();
        t.alignment = TMPro.TextAlignmentOptions.Center;
        t.enableAutoSizing = true;
        t.fontSizeMin = 10;
        t.fontSizeMax = 90;
        t.enableWordWrapping = false;
        if (face == null) {
            face = new Material(t.fontSharedMaterial);        // the game tints its own (Evil Dead's is black, Beetlejuice's blue)
            if (face.HasProperty("_FaceColor")) face.SetColor("_FaceColor", Color.white);
            if (face.HasProperty("_FaceTex")) face.SetTexture("_FaceTex", null);
            if (face.HasProperty("_OutlineWidth")) face.SetFloat("_OutlineWidth", 0f);
        }
        t.fontSharedMaterial = face;
        t.text = "<noparse>" + s + "</noparse>";
        t.color = c;
    }
    static Material face;
}

public class Panel {
    GameObject root, box;
    Image back;
    TMPro.TextMeshProUGUI title, value, timer, lines;
    string place;
    int lastSecs = -1;

    public Panel() {
        root = new GameObject("PadModesPanel");
        UnityEngine.Object.DontDestroyOnLoad(root);
        var c = root.AddComponent<Canvas>();
        c.renderMode = RenderMode.ScreenSpaceOverlay;
        c.sortingOrder = 30000;
        var sc = root.AddComponent<CanvasScaler>();
        sc.uiScaleMode = CanvasScaler.ScaleMode.ScaleWithScreenSize;
        sc.referenceResolution = new Vector2(1920, 1080);
        box = new GameObject("box");
        box.transform.SetParent(root.transform, false);
        back = box.AddComponent<Image>();
        title = Text("title", 0.55f, 1.0f);
        value = Text("value", 0.22f, 0.58f);
        timer = Text("timer", 0.0f, 0.24f);
        lines = Text("lines", -0.9f, -0.04f);      // PAD-2039: a blocks mode's text lines, under the panel
        lines.enableWordWrapping = true;
    }

    TMPro.TextMeshProUGUI Text(string n, float y0, float y1) {
        var g = new GameObject(n);
        g.transform.SetParent(box.transform, false);
        var rt = g.AddComponent<RectTransform>();
        rt.anchorMin = new Vector2(0.04f, y0);
        rt.anchorMax = new Vector2(0.96f, y1);
        rt.offsetMin = rt.offsetMax = Vector2.zero;
        var t = g.AddComponent<TMPro.TextMeshProUGUI>();
        t.alignment = TMPro.TextAlignmentOptions.Center;
        t.enableAutoSizing = true;
        t.fontSizeMin = 10;
        t.fontSizeMax = 200;
        t.enableWordWrapping = false;
        return t;
    }

    // PAD-2367: a text's own box (x y w h, percent of the panel), or its row of the panel when it has none
    static void Row(TMPro.TextMeshProUGUI t, string at, float y0, float y1) {
        var rt = t.GetComponent<RectTransform>();
        rt.anchorMin = new Vector2(0.04f, y0);
        rt.anchorMax = new Vector2(0.96f, y1);
        t.fontSizeMax = 200;
        if (at.Trim().Length == 0) return;
        var b = Files.Box(at);
        rt.anchorMin = new Vector2(b[0] / 100f, 1f - (b[1] + b[3]) / 100f);
        rt.anchorMax = new Vector2((b[0] + b[2]) / 100f, 1f - b[1] / 100f);
        t.fontSizeMax = 600;                                   // autosized to the box: its height is what bounds it
    }

    public void Show(bool on) { if (root.activeSelf != on) root.SetActive(on); }

    public void Set(CMode m) {
        Show(true);
        string p = m.Get("panel", "middle");
        string pa = m.Get("panel_at", ""), key = p + "|" + pa + "|" + m.Get("title_at", "") + "|" + m.Get("value_at", "") + "|" + m.Get("timer_at", "");
        if (key != place) {
            place = key;
            var rt = box.GetComponent<RectTransform>();
            float y0 = p == "top" ? 0.70f : p == "bottom" ? 0.03f : 0.36f;
            rt.anchorMin = new Vector2(0.22f, y0);
            rt.anchorMax = new Vector2(0.78f, y0 + 0.27f);
            bool over = p == "bottom";
            float high = 0.86f;                                // the lines' room, in panel heights
            if (pa.Trim().Length > 0) {                        // PAD-2367: the panel's own box, percent of the screen
                var b = Files.Box(pa);
                rt.anchorMin = new Vector2(b[0] / 100f, 1f - (b[1] + b[3]) / 100f);
                rt.anchorMax = new Vector2((b[0] + b[2]) / 100f, 1f - b[1] / 100f);
                high = 0.23f / (b[3] / 100f);
                over = b[1] + b[3] + 24 > 100 && b[1] >= 24;
            }
            Row(title, m.Get("title_at", ""), 0.55f, 1.0f);
            Row(value, m.Get("value_at", ""), 0.22f, 0.58f);
            Row(timer, m.Get("timer_at", ""), 0.0f, 0.24f);
            rt.offsetMin = rt.offsetMax = Vector2.zero;
            var lr = lines.GetComponent<RectTransform>();      // under the panel; over it at the bottom
            lr.anchorMin = new Vector2(0.04f, over ? 1.04f : -0.04f - high);
            lr.anchorMax = new Vector2(0.96f, over ? 1.04f + high : -0.04f);
        }
        back.color = Colour(m.Get("panel_color", "000000b0"));
        Style(title, m.Get("font_title", ""), m.Get("title_color", "ffffff"));
        Style(value, m.Get("font_value", ""), m.Get("value_color", "ffdc00"));
        Style(timer, m.Get("font_timer", ""), m.Get("timer_color", "ffffff"));
        title.text = m.Title;
        var prog = BPlayer.Prog(m);
        value.text = (prog ?? m.Total).ToString("N0", CultureInfo.InvariantCulture);
        lines.text = string.Join("\n", BPlayer.ScreenLines(m).Select(kv =>
            "<color=#" + (kv.Value & 0xffffff).ToString("x6") + "><noparse>" + kv.Key + "</noparse></color>").ToArray());
        lastSecs = -1;
        Timer(m);
    }

    // PAD-2130: the settings page: the title and fonts as m has them, our value and the two lines of help
    public void Page(CMode m, string val, string help, string note = "") {
        Set(m);
        value.text = "<noparse>" + val + "</noparse>";
        timer.text = "<noparse>" + help + "</noparse>";
        lines.text = note.Length > 0 ? "<noparse>" + note + "</noparse>" : "";      // PAD-2367: what a mode's own row does
    }

    public void Timer(CMode m) {
        int secs = m.EndsAt > 0 ? Mathf.Max(0, Mathf.CeilToInt(m.EndsAt - PadTime.Now)) : -1;
        if (secs == lastSecs) return;
        lastSecs = secs;
        timer.text = secs < 0 ? "" : secs.ToString(CultureInfo.InvariantCulture);
    }

    static Material face;

    static void Style(TMPro.TextMeshProUGUI t, string font, string rgba) {
        var f = Port.Font(font);
        if (f != null && t.font != f) t.font = f;
        if (f == null) Plain(t);
        t.color = Colour(rgba);
    }

    // the game tints its own font (Evil Dead's is black, on our black page)
    internal static void Plain(TMPro.TextMeshProUGUI t) {
        if (t.fontSharedMaterial == null) return;
        if (face == null) {
            face = new Material(t.fontSharedMaterial);
            if (face.HasProperty("_FaceColor")) face.SetColor("_FaceColor", Color.white);
            if (face.HasProperty("_FaceTex")) face.SetTexture("_FaceTex", null);
            if (face.HasProperty("_OutlineWidth")) face.SetFloat("_OutlineWidth", 0f);
        }
        t.fontSharedMaterial = face;
    }

    public static Color Colour(string hex) {
        hex = (hex ?? "").TrimStart('#');
        uint v;
        if (!uint.TryParse(hex, NumberStyles.HexNumber, CultureInfo.InvariantCulture, out v)) return Color.white;
        if (hex.Length == 6) v = (v << 8) | 0xff;
        return new Color(((v >> 24) & 0xff) / 255f, ((v >> 16) & 0xff) / 255f, ((v >> 8) & 0xff) / 255f, (v & 0xff) / 255f);
    }
}

// The title's names, for the port report.
public static class Port {
    static Dictionary<string, TMPro.TMP_FontAsset> fonts;
    static bool measured;
    static long scaleSeen;

    public static TMPro.TMP_FontAsset Font(string name) {
        if (fonts == null) {
            fonts = new Dictionary<string, TMPro.TMP_FontAsset>();
            foreach (var f in Resources.FindObjectsOfTypeAll<TMPro.TMP_FontAsset>())
                if (f != null && !fonts.ContainsKey(f.name)) fonts[f.name] = f;
        }
        TMPro.TMP_FontAsset a;
        return !string.IsNullOrEmpty(name) && fonts.TryGetValue(name, out a) ? a : null;
    }

    static string Json(string s) {
        var b = new StringBuilder("\"");
        foreach (char c in s ?? "") {
            if (c == '"' || c == '\\') b.Append('\\').Append(c);
            else if (c < ' ') b.AppendFormat("\\u{0:x4}", (int)c);
            else b.Append(c);
        }
        return b.Append('"').ToString();
    }

    static string List(IEnumerable<string> l) { return "[" + string.Join(", ", l.Select(Json).ToArray()) + "]"; }
    static string Map(IEnumerable<KeyValuePair<string, string>> l) {
        return "{" + string.Join(", ", l.Select(kv => Json(kv.Key) + ": " + Json(kv.Value)).ToArray()) + "}";
    }

    public static void WriteIfAsked() {
        string to = Environment.GetEnvironmentVariable("PADMODES_PORT");
        if (string.IsNullOrEmpty(to)) return;
        try {
            Font("");
            var sw = Glue.Switches().Where(s => !string.IsNullOrEmpty(s.Sym)).ToList();
            var lamps = Glue.Lamps();
            var voices = Glue.Voices();
            var modes = Glue.GameModes();
            var b = new StringBuilder("{\n");
            b.Append("  \"engine\": \"unity\",\n");
            b.Append("  \"framework\": " + Json(Glue.Framework) + ",\n");
            b.Append("  \"product\": " + Json(Application.productName) + ",\n");
            b.Append("  \"unity\": " + Json(Application.unityVersion) + ",\n");
            b.Append("  \"game_version\": " + Json(Application.version) + ",\n");
            b.Append("  \"runtime\": " + Json(Loader.Version) + ",\n");
            b.Append("  \"switches\": " + List(sw.Select(s => s.Sym)) + ",\n");
            b.Append("  \"switch_ids\": {" + string.Join(", ", sw.Select(s => Json(s.Sym) + ": " + s.Num).ToArray()) + "},\n");
            b.Append("  \"switch_labels\": " + Map(sw.Select(s => new KeyValuePair<string, string>(s.Sym, s.Label))) + ",\n");
            b.Append("  \"lamps\": " + List(lamps) + ",\n");
            b.Append("  \"sounds\": " + List(voices.Keys.OrderBy(x => x, StringComparer.Ordinal)) + ",\n");
            b.Append("  \"sound_paths\": " + Map(voices.OrderBy(kv => kv.Key, StringComparer.Ordinal)) + ",\n");
            b.Append("  \"game_modes\": " + List(modes) + ",\n");
            b.Append("  \"mode_classes\": " + List(Glue.ModeClasses()) + ",\n");
            b.Append("  \"fonts\": " + List(fonts.Keys.OrderBy(x => x, StringComparer.Ordinal)) + ",\n");
            b.Append("  \"score_tags\": " + List(Glue.ScoreTags()) + ",\n");
            b.Append("  \"mode_tags\": " + List(Glue.ModeTags()) + ",\n");
            b.Append("  \"points_scale\": " + scaleSeen + "\n}\n");
            File.WriteAllText(to, b.ToString());
            Loader.Log("port report written to " + to + ": " + sw.Count + " switches, " + lamps.Count + " lamps, " +
                voices.Count + " callouts, " + modes.Count + " game modes, " + fonts.Count + " fonts" +
                (scaleSeen > 0 ? ", points scale " + scaleSeen : ", points scale not measured yet"));
        } catch (Exception e) { Loader.Log("port report: " + e); }
    }

    // The first ball of a game with PADMODES_PORT set: one award of 1,000 through the game's
    // own scoring tells the title's points scale.
    public static void Measure(PadRuntime r) {
        if (measured || string.IsNullOrEmpty(Environment.GetEnvironmentVariable("PADMODES_PORT"))) return;
        measured = true;
        long before = Glue.PlayerScore();
        Glue.Award(1000);
        long got = Glue.PlayerScore() - before;
        scaleSeen = got / 1000;
        Loader.Log("points scale: an award of 1000 scored " + got + " (" + Glue.ScoreNote() + ")");
        WriteIfAsked();
    }
}

// ------------------------------------------------------------------ the input trace (PAD-1806)
// Every switch change of each game (the game's own logical states, polled each frame: the Warden
// board's numbers), the switches made at its start, each ball's end and the game's end with the
// scores, and our mode lines - for a replay of a game played on a machine. The same file and
// lines as the P-ROC and Godot runtimes: /game/logs/pad_input_trace (PAD_INPUT_TRACE), written
// every 2 s and at each ball's end; a game event at once (a replay waits for them). Over 2 MB it
// moves to .1 at the next game's start. At the game's start the settings as the game found them
// (/game/code/config, /game/audits, /game/game_settings, /game/*.json|*.config) are copied aside;
// at its end, with a USB stick in (/game/media), the trace, the mode log and those settings go on
// the stick in pad_logs/. pad/modes/no_input_trace turns it off. Nothing here may throw into the
// game: every step is guarded.
public class Trace {
    const long Max = 2L * 1024 * 1024;
    const long LeadMs = 15000, FlushMs = 2000;
    const string Stick = "/game/media";
    static readonly System.Diagnostics.Stopwatch clock = System.Diagnostics.Stopwatch.StartNew();
    public static Trace On;
    // PAD-2469: every change of the score too, for a video of a replay
    static readonly bool SayScores = Environment.GetEnvironmentVariable("PAD_TRACE_SCORES") == "1";

    readonly string path, key, version, logPath, settingsAt;
    readonly object gate = new object();
    readonly List<KeyValuePair<long, string>> lead = new List<KeyValuePair<long, string>>();
    List<string> buf = new List<string>();
    readonly long[] scores = new long[4];
    bool inGame;
    int game, balls, lastPlayer;
    long flushedAt, costTicks;
    bool[] state;              // the switches as last polled
    List<int> polled;          // the numbers the game answers for (the first poll finds them)

    public static long Ms() { return clock.ElapsedMilliseconds; }

    Trace(string path, string key, string version, string logPath) {
        this.path = path; this.key = key; this.version = version; this.logPath = logPath;
        settingsAt = Path.Combine(Path.GetDirectoryName(path) ?? "/game/logs", "pad_game_settings");
    }

    public static Trace Make(string dir, Dictionary<string, string> title, string logPath) {
        try {
            if (System.IO.File.Exists(Path.Combine(dir, "no_input_trace"))) {
                Loader.Log(dir + "/no_input_trace is there: no input trace");
                return null;
            }
            string p = Environment.GetEnvironmentVariable("PAD_INPUT_TRACE");
            if (string.IsNullOrEmpty(p)) p = "/game/logs/pad_input_trace";
            Directory.CreateDirectory(Path.GetDirectoryName(p));
            string k, v;
            if (!title.TryGetValue("trace_game", out k) || k.Length == 0) k = "unity";
            if (!title.TryGetValue("trace_version", out v)) v = "";
            On = new Trace(p, k, v, logPath);
            Loader.Log("input trace: " + p + " (" + k + " " + v + ")");
            return On;
        } catch (Exception e) { Loader.Log("input trace: off (" + e.Message + ")"); return null; }
    }

    // Each frame: the switches that changed, and the 2 s flush.
    public void Poll() {
        if (polled == null) {
            polled = new List<int>();
            state = new bool[256];
            for (int n = 0; n < 256; n++)
                try { state[n] = Glue.SwitchHeld(n); polled.Add(n); } catch (Exception) { }
            return;
        }
        foreach (int n in polled) {
            bool on;
            try { on = Glue.SwitchHeld(n); } catch (Exception) { continue; }
            if (on == state[n]) continue;
            state[n] = on;
            Edge(n, on);
        }
        try {
            if (Glue.HasPlayers()) {
                int pl = Glue.Player();
                if (pl >= 0 && pl < 4) {
                    long was = scores[pl];
                    scores[pl] = Glue.PlayerScore(); lastPlayer = pl;
                    if (SayScores && inGame && scores[pl] != was)
                        lock (gate) buf.Add("[score] " + Ms() + " ms player " + (pl + 1) + " " + scores[pl]);
                }
            }
        } catch (Exception) { }
        if (inGame && buf.Count > 0 && Ms() - flushedAt >= FlushMs) Flush();
    }

    void Edge(int sw, bool on) {
        long ms = Ms();
        string line = "[sw] " + ms + " ms " + (on ? "+" : "-") + sw + "h";
        lock (gate) {
            if (inGame) { buf.Add(line); return; }
            lead.Add(new KeyValuePair<long, string>(ms, line));
            while (lead.Count > 0 && ms - lead[0].Key > LeadMs) lead.RemoveAt(0);
        }
    }

    public void ModeLine(string msg) {
        bool now;
        lock (gate) {
            if (!inGame) return;
            buf.Add("[mode] " + Ms() + " ms " + msg);
            now = msg.StartsWith("game event ", StringComparison.Ordinal);
        }
        if (now) Flush();            // at once: a replay waits for the game's own events (spkreplay.py)
    }

    public void GameStart() {
        if (inGame) GameOver(true);
        try { var fi = new FileInfo(path); if (fi.Exists && fi.Length > Max) { System.IO.File.Delete(path + ".1"); fi.MoveTo(path + ".1"); } }
        catch (Exception) { }
        var closed = new List<int>();
        if (polled != null)
            foreach (int n in polled) if (state[n]) closed.Add(n);
        long ms = Ms();
        lock (gate) {
            game++; balls = 0; lastPlayer = 0;
            for (int i = 0; i < 4; i++) scores[i] = 0;
            inGame = true;
            buf = lead.Select(kv => kv.Value).ToList();
            lead.Clear();
            buf.Add("[trace] " + ms + " ms game " + game + " start at " +
                    (long)(DateTime.UtcNow - new DateTime(1970, 1, 1)).TotalSeconds + " - " + key + " " + version +
                    ", switches 0..255, spooky unity");
            buf.Add("[swstate] " + ms + " ms closed " + string.Join(",", closed.Select(n => n.ToString()).ToArray()));
            flushedAt = ms;
        }
        Snapshot();
    }

    // A ball's end: once per ball (the runtime calls it as its ball ends), the player whose ball it was.
    public void BallEnd() {
        lock (gate) {
            if (!inGame) return;
            balls++;
            buf.Add("[trace] " + Ms() + " ms ball_end " + balls + " player " + (lastPlayer + 1) + " scores " + Scores());
        }
        Flush();
    }

    public void GameOver(bool cut = false) {
        lock (gate) {
            if (!inGame) return;
            buf.Add("[trace] " + Ms() + " ms game " + game + " over" + (cut ? " (cut short)" : "") + " scores " + Scores());
        }
        Flush();
        lock (gate) inGame = false;
        Loader.Log("input trace: game " + game + " written, " + costTicks * 1000 / System.Diagnostics.Stopwatch.Frequency +
                   " ms of writing");
        ToStick();
    }

    string Scores() { return string.Join(" ", scores.Select(s => s.ToString()).ToArray()); }

    void Flush() {
        List<string> out_;
        lock (gate) {
            if (buf.Count == 0) return;
            out_ = buf; buf = new List<string>();
            flushedAt = Ms();
        }
        long t0 = clock.ElapsedTicks;
        try { System.IO.File.AppendAllText(path, string.Join("\n", out_.ToArray()) + "\n"); }
        catch (Exception e) { Loader.Log("input trace: cannot write " + path + ": " + e.Message); }
        costTicks += clock.ElapsedTicks - t0;
    }

    // The settings as this game found them, for its replay (the game's end changes its audits),
    // kept by their path under /game.
    void Snapshot() {
        string to = settingsAt;
        System.Threading.ThreadPool.QueueUserWorkItem(_ => {
            try {
                if (Directory.Exists(to)) Directory.Delete(to, true);
                foreach (var d in new[] { "code/config", "audits", "game_settings" })
                    CopyDir(Path.Combine("/game", d), Path.Combine(Path.Combine(to, "game"), d));
                if (Directory.Exists("/game"))
                    foreach (var f in Directory.GetFiles("/game"))
                        if (f.EndsWith(".json") || f.EndsWith(".config")) CopyFile(f, Path.Combine(Path.Combine(to, "game"), Path.GetFileName(f)));
            } catch (Exception e) { Loader.Log("input trace: the settings could not be copied aside: " + e.Message); }
        });
    }

    // the settings and audits only: small files (firmware and tools beside them are the update's own)
    static void CopyDir(string from, string to) {
        if (!Directory.Exists(from)) return;
        foreach (var f in Directory.GetFiles(from)) CopyFile(f, Path.Combine(to, Path.GetFileName(f)));
    }

    static void CopyFile(string f, string to) {
        try {
            if (new FileInfo(f).Length > 1024 * 1024) return;
            Directory.CreateDirectory(Path.GetDirectoryName(to));
            System.IO.File.Copy(f, to, true);
        } catch (Exception) { }
    }

    // In the background (a stick is slow); only when a stick is mounted there, never onto the disk below.
    void ToStick() {
        string p = path, log = logPath, set = settingsAt;
        string info = "title " + key + "\nversion " + version + "\nruntime unity\n";
        System.Threading.ThreadPool.QueueUserWorkItem(_ => {
            try {
                if (!System.IO.File.ReadAllText("/proc/mounts").Contains(" " + Stick + " ")) return;
                string d = Path.Combine(Stick, "pad_logs");
                Directory.CreateDirectory(d);
                foreach (var f in new[] { p, p + ".1" })
                    if (System.IO.File.Exists(f)) System.IO.File.Copy(f, Path.Combine(d, Path.GetFileName(f)), true);
                if (System.IO.File.Exists(log)) System.IO.File.Copy(log, Path.Combine(d, "pad_modes.log"), true);
                string ds = Path.Combine(d, "settings");
                if (Directory.Exists(ds)) Directory.Delete(ds, true);
                if (Directory.Exists(set))
                    foreach (var f in Directory.GetFiles(set, "*", SearchOption.AllDirectories))
                        CopyFile(f, Path.Combine(ds, f.Substring(set.Length).TrimStart('/')));
                System.IO.File.WriteAllText(Path.Combine(d, "info.txt"), info);
                try { System.Diagnostics.Process.Start("sync"); } catch (Exception) { }
                Loader.Log("input trace: on the USB stick (" + d + ")");
            } catch (Exception e) { Loader.Log("input trace: the USB stick copy failed: " + e.Message); }
        });
    }
}

// PAD-2137: co-op play and teams (title.cfg coop = on | coop | teams; the Co-op Play row on the settings page), as
// tools/jjp_emu/jjpmodes.c does it.  Co-op: every player is one team, the modes' progress is the team's.  Teams:
// players 1 and 3 against 2 and 4, each team with its own progress.  A banner of the team scores at each ball start,
// the result at the game's end, and co-op's best team score for 2, 3 and 4 players in pad_coop.scores.  Also a
// mode's online lines: counts added to the score feed's report for online co-op.
public static class Coop {
    public static int Game;                      // this game's Co-op Play: 0 off, 1 co-op, 2 teams
    static readonly long[] sc = new long[4];     // each player's score as last seen
    static int players, lastSide = -1;
    static bool inGame;
    static readonly long[] best = new long[5];   // co-op's records, by players
    static string recPath;
    static Panel panel;
    static CMode style;
    static float hideAt = -1f;
    static readonly System.Text.RegularExpressions.Regex CountName =
        new System.Text.RegularExpressions.Regex("^[A-Za-z0-9_.-]{1,23}$");
    static readonly string[] Whens = { "start", "shot", "won", "end" };
    [DllImport("libc.so.6")] static extern int rename(string from, string to);

    public static bool CountNameOk(string n) { return n != null && CountName.IsMatch(n); }

    // 0-based player -> side: co-op 1; teams 1 (players 1, 3) or 2 (players 2, 4); off: the player's own
    public static int Side(int p) { return Game == 1 ? 1 : Game == 2 ? (p & 1) + 1 : p + 1; }

    // the side's total, the player up's score as it is now
    public static long SideScore(int p, long now) {
        See(p, now);
        long t = 0;
        for (int i = 0; i < 4; i++) if (Side(i) == Side(p)) t += sc[i];
        return t;
    }

    static void See(int p, long s) { if (p >= 0 && p < 4) { if (s > sc[p]) sc[p] = s; if (p + 1 > players) players = p + 1; } }

    public static string Who() {
        if (Game == 0) return "";
        int p = Glue.Player();
        return " - player " + (p + 1) + (Game == 1 ? ", for the team" : ", for team " + Side(p));
    }

    public static void Ready() {
        // no levels row: no SavePath, and Mono's GetDirectoryName("") throws, which stopped PadRuntime.Load here
        string sp = PadLevels.SavePath;
        recPath = Path.Combine(string.IsNullOrEmpty(sp) ? "." : (Path.GetDirectoryName(sp) ?? "."), "pad_coop.scores");
        if (!PadLevels.CoOn) return;
        try {
            if (System.IO.File.Exists(recPath))
                foreach (var raw in System.IO.File.ReadAllLines(recPath)) {
                    var w = raw.Trim().Split((char[])null, StringSplitOptions.RemoveEmptyEntries);
                    int n; long v;
                    if (w.Length == 2 && int.TryParse(w[0], out n) && long.TryParse(w[1], out v) && n >= 2 && n <= 4 && v > 0) best[n] = v;
                }
        } catch (Exception e) { Loader.Log("co-op: records not read (" + e.Message + ")"); }
        Loader.Log("co-op: Co-op Play " + PadLevels.CoNames[PadLevels.Co] + " (title.cfg default " + PadLevels.CoNames[PadLevels.CoDef] +
                   "); records " + recPath + ": 2 players " + best[2] + ", 3 players " + best[3] + ", 4 players " + best[4]);
    }

    static void SaveRecords() {
        var b = new StringBuilder("# PAD co-op records: players, best team score\n");
        for (int n = 2; n <= 4; n++) if (best[n] > 0) b.Append(n + " " + best[n] + "\n");
        string tmp = recPath + ".new";
        System.IO.File.WriteAllText(tmp, b.ToString());
        if (rename(tmp, recPath) != 0) { System.IO.File.Copy(tmp, recPath, true); System.IO.File.Delete(tmp); }
    }

    public static void GameStart() {
        Game = PadLevels.CoOn && PadLevels.CpGame == 0 ? PadLevels.Co : 0;   // PAD-2131: none in a competition game
        Array.Clear(sc, 0, 4);
        players = 0; lastSide = -1; inGame = true;
        Hide();
        if (!PadLevels.CoOn) return;
        Loader.Log(Game == 1 ? "co-op: game start - Co-op: the players are one team" :
                   Game == 2 ? "co-op: game start - Teams: players 1 and 3 against 2 and 4" :
                   "co-op: game start - Off: each player for themselves");
    }

    static int Players() { int n = 0; try { n = Glue.NumPlayers(); } catch (Exception) { } return Math.Max(players, Math.Min(4, n)); }

    static long Team(int side) { long t = 0; for (int i = 0; i < 4; i++) if (Side(i) == side) t += sc[i]; return t; }

    // a ball starts: in a teams game the side up's progress comes back (the other side's put by), then the banner
    public static void BallStart(List<CMode> all) {
        if (Game == 0) return;
        int p = Glue.Player();
        See(p, Glue.PlayerScore());
        int side = Side(p);
        if (Game == 2 && lastSide >= 0 && side != lastSide) {
            foreach (var m in all) {
                m.Sides[lastSide] = new SideState {
                    Hits = m.Hits, RunsGame = m.RunsGame, RanThisGame = m.RanThisGame, EndedAt = m.EndedAt,
                    Also = m.StartAlso.Select(a => a.Got).ToArray() };
                SideState st;
                if (m.Sides.TryGetValue(side, out st)) {
                    m.Hits = st.Hits; m.RunsGame = st.RunsGame; m.RanThisGame = st.RanThisGame; m.EndedAt = st.EndedAt;
                    for (int i = 0; i < m.StartAlso.Count && i < st.Also.Length; i++) m.StartAlso[i].Got = st.Also[i];
                } else {
                    m.Hits = 0; m.RunsGame = 0; m.RanThisGame = false; m.EndedAt = 0f;
                    foreach (var a in m.StartAlso) a.Got = 0;
                }
            }
            Loader.Log("teams: team " + side + " up (player " + (p + 1) + "): its own progress toward the modes " +
                       string.Join(", ", all.Select(m => m.Name + " " + m.Hits).ToArray()));
        }
        lastSide = side;
        int n = Players();
        if (n < 2) return;
        string val = Game == 1 ? "TEAM SCORE " + Team(1).ToString("N0", CultureInfo.InvariantCulture)
                               : "TEAM 1 " + Team(1).ToString("N0", CultureInfo.InvariantCulture) + "  TEAM 2 " +
                                 Team(2).ToString("N0", CultureInfo.InvariantCulture);
        Loader.Log("co-op banner: " + val + " (" + n + " players, player " + (p + 1) + " up)");
        Show(Game == 1 ? "CO-OP PLAY" : "TEAM PLAY", val, "", 4f);
    }

    // the game is over: the result, and co-op's record
    public static void GameEnd() {
        if (!inGame) return;
        inGame = false;
        if (Game == 0) return;
        try { See(Glue.Player(), Glue.PlayerScore()); } catch (Exception) { }
        int n = Players();
        if (Game == 1) {
            long t = Team(1);
            bool rec = n >= 2 && n <= 4 && t > best[n];
            if (rec) { best[n] = t; try { SaveRecords(); } catch (Exception e) { Loader.Log("co-op: record NOT saved (" + e.Message + ")"); } }
            Loader.Log("co-op: game over - " + n + " players, team score " + t + (rec ? ", a new record" : "") +
                       " (record " + (n >= 2 && n <= 4 ? best[n] : 0) + ")");
            if (n >= 2) Show("CO-OP " + n + " PLAYERS", t.ToString("N0", CultureInfo.InvariantCulture), rec ? "NEW CO-OP RECORD" : "", 10f);
        } else {
            long a = Team(1), b = Team(2);
            string res = a == b ? "A TIE" : a > b ? "TEAM 1 WINS" : "TEAM 2 WINS";
            Loader.Log("teams: game over - team 1 (players 1" + (n >= 3 ? ", 3" : "") + ") " + a + ", team 2 (players 2" +
                       (n >= 4 ? ", 4" : "") + ") " + b + ": " + (a == b ? "a tie" : a > b ? "team 1 wins" : "team 2 wins"));
            if (n >= 2) Show(res, "TEAM 1 " + a.ToString("N0", CultureInfo.InvariantCulture) + "  TEAM 2 " +
                             b.ToString("N0", CultureInfo.InvariantCulture), "", 10f);
        }
        Cards.GameOver(sc, n, Loader.Log);       // PAD-2496: the awards wait for the result
    }

    static void Show(string title, string val, string foot, float secs) {
        try {
            if (style == null) {
                style = new CMode { File = "coop", Name = "coop" };
                foreach (var kv in PadRuntime.TitleKeys) style.K[kv.Key] = kv.Value;   // title.cfg's fonts and colours
                style.K["panel"] = "top";
            }
            if (panel == null) panel = new Panel();
            style.Title = title;
            panel.Page(style, val, foot);
            hideAt = PadTime.Now + secs;
        } catch (Exception e) { Loader.Log("co-op: drawing failed: " + e.Message); }
    }

    public static bool Up { get { return hideAt > 0f; } }   // its result or records on the screen
    public static void Hide() { hideAt = -1f; Cards.Queue.Clear(); try { if (panel != null) panel.Show(false); } catch (Exception) { } }

    // once a frame: the player up's score, and the banner's time
    public static void Tick() {
        if (inGame && Game != 0 && Glue.HasPlayers()) See(Glue.Player(), Glue.PlayerScore());
        if (hideAt <= 0f || PadTime.Now < hideAt) return;
        if (inGame || Cards.Queue.Count == 0) { Hide(); return; }
        var c = Cards.Queue[0];                  // PAD-2496: the next award
        Cards.Queue.RemoveAt(0);
        Show(c.Title, c.Who, c.Foot, Cards.Seconds);
    }

    // ---- online lines: online = <start|shot|won|end> <count> <n> [switch]
    public static void ReadOnline(CMode m) {
        foreach (var line in m.Get("online", "").Split('\n')) {
            var w = line.Trim().Split((char[])null, StringSplitOptions.RemoveEmptyEntries);
            if (w.Length == 0) continue;
            int when = Array.IndexOf(Whens, w[0].ToLowerInvariant());
            long n;
            string bad = null;
            if (w.Length < 3 || w.Length > 4) bad = "want online = <start|shot|won|end> <count> <n> [switch]";
            else if (when < 0) bad = "when is start, shot, won or end";
            else if (!CountNameOk(w[1])) bad = "a count's name is letters, digits, _ - .";
            else if (!long.TryParse(w[2], NumberStyles.AllowLeadingSign, CultureInfo.InvariantCulture, out n) || n == 0) bad = "n is a whole number, not 0";
            else if (w.Length == 4 && when != 1) bad = "only a shot line names a switch";
            else if (m.Online.Count >= 8) bad = "8 online lines a mode at most";
            else {
                var o = new Onl { When = when, Count = w[1], N = n };
                if (w.Length == 4) {
                    o.Sw = PadRuntime.FindSwitch(w[3]);
                    if (o.Sw < 0) { Loader.Log(m.File + ": online = " + line.Trim() + ": no switch " + w[3] + "; line ignored"); continue; }
                }
                m.Online.Add(o);
                continue;
            }
            Loader.Log(m.File + ": online = " + line.Trim() + ": " + bad + "; line ignored");
        }
        if (m.Online.Count > 0) Loader.Log(m.File + ": " + m.Online.Count + " online line(s)");
    }

    // a mode starts (0), scores a shot on sw (1), is won (2) or ends (3): its online lines for that add to the counts
    public static void Online(CMode m, int when, int sw) {
        if (m.Online.Count == 0 || Feed.On == null) return;
        foreach (var o in m.Online) {
            if (o.When != when || (when == 1 && o.Sw >= 0 && o.Sw != sw)) continue;
            long now;
            if (Feed.On.Count(o.Count, o.N, out now))
                Loader.Log("\"" + m.Name + "\": online " + Whens[when] + ": " + o.Count + " " + (o.N > 0 ? "+" : "") + o.N + " (now " + now + ")");
        }
    }
}

// The Network tab's Score feed (PAD-2101): modes/scorefeed.cfg (pinball_decryptor/plugins/mode_feed.py) names the
// owner's server; each game's final scores are posted there as Stern's are (PAD-1204), and with "live" each thing
// that happens while it is played (PAD-1575).  A thread of its own posts, one at a time (HTTP/1.0): a report gets up
// to 3 tries 10 s apart, 5 s each; a live event one try of 1.5 s, and one not taken holds the next ones back 5 s.
// The game never waits.  The game shows only the player up's score: each player's highest seen is kept.
public class Feed {
    const int Tries = 3, GapMs = 10000, WaitMs = 5000, LiveWaitMs = 1500, LiveHoldMs = 5000, ScoreGapMs = 500;
    public static Feed On;
    static readonly System.Diagnostics.Stopwatch clock = System.Diagnostics.Stopwatch.StartNew();
    readonly string url, host, path, title, port;
    readonly int tcpPort;
    readonly bool live;
    readonly object gate = new object();
    readonly List<string[]> queue = new List<string[]>();    // {kind, game number or event, body}
    readonly long[] scores = new long[4];
    int games, seq, players, player, ball;
    bool inGame;
    public string Host { get { return host; } }                // PAD-2466: the photos ask the same app
    public string PostPath { get { return path; } }
    public string Title { get { return title; } }
    public int TcpPort { get { return tcpPort; } }
    public int Games { get { return games; } }
    public bool IsLive { get { return live; } }               // PAD-2580: chat's vote
    public bool InGame { get { return inGame; } }
    public static Action<byte[]> Answers;                     // PAD-2580: gets each live event's answer, on this thread
    string challenge;
    long scoreAt = -ScoreGapMs, holdUntil;
    // PAD-2137: online co-op (scorefeed.cfg's online / team / machine / key lines) and this game's online counts
    public const int CountsMax = 8;
    string campaign = "", team = "", machine = "", key = "";
    readonly List<KeyValuePair<string, long>> counts = new List<KeyValuePair<string, long>>();
    bool countsFullSaid;

    Feed(string url, string host, int tcpPort, string path, string title, string port, bool live) {
        this.url = url; this.host = host; this.tcpPort = tcpPort; this.path = path;
        this.title = title; this.port = port; this.live = live;
        var th = new System.Threading.Thread(Run) { IsBackground = true, Name = "pad-score-feed" };
        th.Start();
    }

    public static void Make(string dir) {
        try {
            string p = Path.Combine(dir, "scorefeed.cfg");
            if (!System.IO.File.Exists(p)) return;
            string u = "", t = "", pt = "", oc = "", ot = "", om = "", ok = "";
            bool lv = false, off = false;
            foreach (var raw in System.IO.File.ReadAllLines(p)) {
                string ln = raw.Trim();
                if (ln.StartsWith("feed ", StringComparison.Ordinal)) u = ln.Substring(5).Trim();
                else if (ln.StartsWith("title ", StringComparison.Ordinal)) t = ln.Substring(6).Trim();
                else if (ln.StartsWith("port ", StringComparison.Ordinal)) pt = ln.Substring(5).Trim();
                else if (ln == "live") lv = true;
                else if (ln == "off") off = true;
                else if (ln.StartsWith("online ", StringComparison.Ordinal)) oc = ln.Substring(7).Trim();   // PAD-2137
                else if (ln.StartsWith("team ", StringComparison.Ordinal)) ot = ln.Substring(5).Trim();
                else if (ln.StartsWith("machine ", StringComparison.Ordinal)) om = ln.Substring(8).Trim();
                else if (ln.StartsWith("key ", StringComparison.Ordinal)) ok = ln.Substring(4).Trim();
            }
            if (off) { Loader.Log("score feed: off (scorefeed.cfg says so)"); return; }
            if (u.Length == 0) { Loader.Log("score feed: scorefeed.cfg names no address - nothing is sent"); return; }
            var m = System.Text.RegularExpressions.Regex.Match(u,
                @"^http://(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})(?::(\d{1,5}))?(/\S*)?$");
            bool good = m.Success;
            for (int i = 1; good && i <= 4; i++) good = int.Parse(m.Groups[i].Value) <= 255;
            int tp = good && m.Groups[5].Success ? int.Parse(m.Groups[5].Value) : 80;
            if (!good || tp <= 0 || tp > 65535) {
                Loader.Log("score feed: " + u + " is not an http:// address with an IPv4 server - nothing is sent");
                return;
            }
            string h = m.Groups[1].Value + "." + m.Groups[2].Value + "." + m.Groups[3].Value + "." + m.Groups[4].Value;
            On = new Feed(u, h, tp, m.Groups[6].Success && m.Groups[6].Value.Length > 0 ? m.Groups[6].Value : "/",
                          t.Length > 0 ? t : "Spooky game", pt, lv);
            Loader.Log("score feed: armed - each game's scores to " + u + (lv ? " (and the live events)" : ""));
            if (lv) PlayerNames.Make(h, tp);                     // PAD-2467
            On.campaign = oc; On.team = ot; On.machine = om; On.key = ok;
            if (oc.Length > 0)
                Loader.Log("score feed: online co-op - campaign \"" + oc + "\", team \"" + ot + "\", machine \"" + om + "\"" +
                           (ok.Length > 0 ? ", with a join key" : ""));
        } catch (Exception e) { Loader.Log("score feed: " + e.Message); }
    }

    // ------------------------------------------------------------------ what the game does (main thread)
    public void GameStart() {
        if (inGame) Loader.Log("score feed: game " + games + " started over before its end - not reported");
        games++; inGame = true;
        for (int i = 0; i < 4; i++) scores[i] = 0;
        players = 1; player = 0; ball = 0; challenge = null;
        running.Clear();
        counts.Clear(); countsFullSaid = false;      // PAD-2137: each game counts from nothing
        if (PlayerNames.On != null) PlayerNames.On.GameStart();  // PAD-2467: before its event, whose answer has the names
        Live("game_start");
    }

    public void BallStart(int who, int number, string challengeName) {
        if (!inGame) return;
        Read();
        int was = player;
        player = who; ball = number;
        if (challengeName != null) challenge = challengeName;
        if (who > players) players = Math.Min(4, who);
        if (was != 0 && who != was) Live("player_change");
        Live("ball_start");
        if (PlayerNames.On != null) PlayerNames.On.BallStart(who);
    }

    public void BallEnd() { if (inGame) { Read(); Live("ball_end"); } }

    public void Poll() {
        if (!inGame) return;
        Read();
        // PAD-2633: against what was sent, so a score the gap held back goes out when the gap is over
        if (live && Sent() != sent && Ms() - scoreAt >= ScoreGapMs) Live("score");
    }

    string sent;                                         // the players and scores last sent live
    readonly List<string> running = new List<string>();  // the modes said to run
    string Sent() { return players + Scores(); }

    // PAD-2633: the names of our modes running now: a live event for each that started or ended since
    public void Modes(IEnumerable<string> names) {
        if (!inGame || !live) return;
        var now = names.ToList();
        foreach (var n in running.Where(n => !now.Contains(n)).ToList()) { running.Remove(n); Live("mode_end", n); }
        foreach (var n in now) if (!running.Contains(n)) { running.Add(n); Live("mode_start", n); }
    }

    // PAD-2750: a run of mode m ended: whose it was, whether it was won, and its points. It goes out before the run's
    // mode_end, on a board or not, with a handicap or not. A practice game's runs are nobody's.
    public void Result(CMode m, bool won) {
        if (!inGame || Practice.Game != null) return;
        Live("mode_result", m.Name, Math.Max(0, Math.Min(3, m.RunPlayer)) + 1, ",\"won\":" + (won ? "true" : "false") +
             ",\"points\":" + Math.Max(0L, (long)m.Total).ToString(CultureInfo.InvariantCulture));
    }

    public void GameEnd() {
        if (!inGame) return;
        Modes(new string[0]);                            // PAD-2633: a mode's end goes out before the game's
        inGame = false;
        Live("game_end");
        if (counts.Count > 0) Loader.Log("score feed: game " + games + " online counts: " + counts.Count);
        if (Practice.Game != null) { Loader.Log("score feed: game " + games + " was a practice game - not posted"); return; }   // PAD-2132
        Put(new[] { "report", games.ToString(), ReportJson() });
    }

    bool Read() {
        try {
            if (!Glue.HasPlayers()) return false;
            int pl = Glue.Player();
            if (pl < 0 || pl > 3) return false;
            long v = Glue.PlayerScore();
            players = Math.Max(players, Math.Min(4, Math.Max(pl + 1, Glue.NumPlayers())));
            if (v > scores[pl]) { scores[pl] = v; return true; }
        } catch (Exception) { }
        return false;
    }

    // PAD-2580: chat took points: the score is lower on purpose (Read keeps the highest it saw)
    public void Lowered() {
        try {
            int pl = Glue.Player();
            if (!inGame || !Glue.HasPlayers() || pl < 0 || pl > 3) return;
            scores[pl] = Glue.PlayerScore();
            if (live) Live("score");
        } catch (Exception) { }
    }

    // ------------------------------------------------------------------ what it posts
    static long Ms() { return clock.ElapsedMilliseconds; }

    public static string Str(string v) {
        if (v == null) return "null";
        var b = new StringBuilder("\"");
        foreach (char c in v) {
            if (c == '"' || c == '\\') b.Append('\\').Append(c);
            else if (c < ' ') b.Append("\\u").Append(((int)c).ToString("x4"));
            else b.Append(c);
        }
        return b.Append('"').ToString();
    }

    string Scores() {
        var l = new List<string>();
        for (int i = 0; i < Math.Max(1, players); i++) l.Add(scores[i].ToString(CultureInfo.InvariantCulture));
        return "[" + string.Join(",", l.ToArray()) + "]";
    }

    static string Unix() {
        long t = (long)(DateTime.UtcNow - new DateTime(1970, 1, 1)).TotalSeconds;
        return t > 1000000000 ? t.ToString(CultureInfo.InvariantCulture) : "null";
    }

    // PAD-2137: a co-op game of 2 or more players is "cooperation", a teams game "team" (Stern's words)
    public static string GameType(string challenge, int coop, int players) {
        return challenge != null ? "challenge" : coop == 1 && players >= 2 ? "cooperation" : coop == 2 && players >= 2 ? "team" : "standard";
    }

    // PAD-2131: a competition game is "competition" (Stern's word), before co-op's words
    public string ReportJson() {
        return OnlineJson("{\"source\":\"PAD score feed\",\"game\":" + Str(title) + ",\"port\":" + Str(port) + ",\"game_number\":" +
               games + ",\"game_type\":\"" + (challenge == null && PadLevels.CpGame != 0 ? "competition" : GameType(challenge, Coop.Game, Math.Max(1, players))) + "\",\"challenge\":" +
               Str(challenge) + ",\"time\":" + Unix() + ",\"players\":" + Math.Max(1, players) + ",\"scores\":" +
               Scores() + PlayerNames.Json(players) + ",\"insider\":null}");
    }

    // PAD-2137: online co-op's fields after the report's own (jjp_feed.c feed_online_json): the campaign, team, machine
    // and join key with a campaign, then the game's counts (with a campaign, or any count)
    string OnlineJson(string o) {
        if (campaign.Length == 0 && counts.Count == 0) return o;
        var b = new StringBuilder(o, 0, o.Length - 1, o.Length + 256);
        if (campaign.Length > 0)
            b.Append(",\"campaign\":" + Str(campaign) + ",\"team\":" + Str(team) + ",\"machine\":" + Str(machine) + ",\"key\":" + Str(key));
        b.Append(",\"counts\":{");
        for (int i = 0; i < counts.Count; i++)
            b.Append((i > 0 ? "," : "") + Str(counts[i].Key) + ":" + counts[i].Value.ToString(CultureInfo.InvariantCulture));
        return b.Append("}}").ToString();
    }

    // PAD-2137: add n to one of this game's online counts (a mode's online line); only in a game, 8 counts a game
    public bool Count(string name, long n, out long now) {
        now = 0;
        if (!inGame || !Coop.CountNameOk(name)) return false;
        int i = counts.FindIndex(kv => kv.Key == name);
        if (i >= 0) { now = counts[i].Value + n; counts[i] = new KeyValuePair<string, long>(name, now); return true; }
        if (counts.Count < CountsMax) { counts.Add(new KeyValuePair<string, long>(name, n)); now = n; return true; }
        if (!countsFullSaid) { countsFullSaid = true; Loader.Log("online co-op: count \"" + name + "\" not kept - this game has 8 counts already"); }
        return false;
    }

    // who: whose event it is, 0 for the player up.  run: how a mode's run went, as JSON fields
    void Live(string ev, string mode = null, int who = 0, string run = "") {
        if (!live) return;
        if (ev == "score") scoreAt = Ms();
        sent = Sent();
        seq++;
        Put(new[] { "live", ev, "{\"source\":\"PAD score feed\",\"event\":\"" + ev + "\",\"seq\":" + seq + ",\"game\":" +
            Str(title) + ",\"game_number\":" + games + ",\"ms\":" + Ms() + ",\"time\":" + Unix() + ",\"players\":" +
            Math.Max(1, players) + ",\"player\":" + (who > 0 ? who : Math.Max(1, player)) + ",\"ball\":" + ball + ",\"scores\":" +
            Scores() + PlayerNames.Json(players) + (mode == null ? "" : ",\"mode\":" + Str(mode) + ",\"kind\":\"card\"" + run) + "}" });
    }

    void Put(string[] item) {
        lock (gate) {
            if (queue.Count >= 64) {                     // full: the oldest live event makes room
                int at = queue.FindIndex(q => q[0] == "live");
                if (at < 0 && item[0] == "live") return;
                if (at >= 0) queue.RemoveAt(at);
            }
            queue.Add(item);
            System.Threading.Monitor.Pulse(gate);
        }
    }

    int Post(string body, int waitMs, out string why) { return Post(host, tcpPort, path, body, waitMs, null, out why); }

    // (status, why): one HTTP/1.0 POST; status 0 when no answer.  sign: a mode board's signature (PAD-2293)
    public static int Post(string host, int tcpPort, string path, string body, int waitMs, string sign, out string why) {
        byte[] got;
        return Ask(host, tcpPort, path, body, waitMs, sign == null ? "" : "X-PAD-Sign: " + sign + "\r\n", 0, out got, out why);
    }

    // (status, why): one HTTP/1.0 request, a GET when body is null; status 0 when no answer.  more: header lines of its
    // own.  most: the answer's body is read too, up to this many bytes (PAD-2467); 0: only its first line
    public static int Ask(string host, int tcpPort, string path, string body, int waitMs, string more, int most,
                          out byte[] answer, out string why) {
        why = "";
        answer = new byte[0];
        long end = Ms() + 2 * waitMs;
        try {
            using (var c = new System.Net.Sockets.TcpClient()) {
                var ar = c.BeginConnect(host, tcpPort, null, null);
                if (!ar.AsyncWaitHandle.WaitOne(waitMs)) { why = "no connection in " + waitMs + " ms"; return 0; }
                c.EndConnect(ar);
                c.SendTimeout = c.ReceiveTimeout = waitMs;
                var data = Encoding.UTF8.GetBytes(body ?? "");
                var head = Encoding.ASCII.GetBytes((body == null ? "GET " : "POST ") + path + " HTTP/1.0\r\nHost: " + (tcpPort == 80 ? host :
                    host + ":" + tcpPort) + "\r\nUser-Agent: PAD-score-feed\r\n" + more +
                    (body == null ? "" : "Content-Type: application/json\r\nContent-Length: " + data.Length + "\r\n") +
                    "Connection: close\r\n\r\n");
                var st = c.GetStream();
                st.Write(head, 0, head.Length);
                st.Write(data, 0, data.Length);
                var got = new byte[256 + (most > 0 ? 1024 + most : 0)];
                int n = 0, at = -1, size = -1;           // at: where its body starts; size: the body's length, when it says
                while (n < got.Length && Ms() < end) {
                    int r = st.Read(got, n, got.Length - n);
                    if (r <= 0) break;
                    n += r;
                    if (most == 0) {
                        if (Encoding.ASCII.GetString(got, 0, n).Contains("\r\n")) break;
                        continue;
                    }
                    if (at < 0) {
                        string h = Encoding.ASCII.GetString(got, 0, Math.Min(n, 2048));
                        int e = h.IndexOf("\r\n\r\n", StringComparison.Ordinal);
                        if (e < 0) continue;
                        at = e + 4;
                        var m = System.Text.RegularExpressions.Regex.Match(h.Substring(0, at),
                            @"\nContent-Length: *(\d{1,8})\r", System.Text.RegularExpressions.RegexOptions.IgnoreCase);
                        if (m.Success) size = int.Parse(m.Groups[1].Value);
                    }
                    if (size >= 0 && n - at >= size) break;
                }
                string line = Encoding.ASCII.GetString(got, 0, Math.Min(n, 256)).Split('\r')[0];
                var parts = line.Split(' ');
                int code;
                if (parts.Length >= 2 && parts[0].StartsWith("HTTP/", StringComparison.Ordinal) &&
                    int.TryParse(parts[1], out code)) {
                    why = line;
                    if (at >= 0 && n - at <= most && (size < 0 || n - at >= size)) {      // a whole one only
                        answer = new byte[size < 0 ? n - at : size];
                        Array.Copy(got, at, answer, 0, answer.Length);
                    }
                    return code;
                }
                why = "no HTTP answer";
                return 0;
            }
        } catch (Exception e) { why = e.Message; return 0; }
    }

    bool Idle() { lock (gate) return queue.Count == 0; }

    void Run() {
        while (true) {
            string[] it;
            lock (gate) {
                while (queue.Count == 0) System.Threading.Monitor.Wait(gate);
                it = queue[0]; queue.RemoveAt(0);
            }
            string why;
            if (it[0] == "live") {
                var nm = PlayerNames.On;                       // PAD-2467
                if (Ms() < holdUntil) { if (nm != null) nm.Answered(it[1], 0, null); continue; }
                byte[] answer;
                var chat = Answers;                            // PAD-2580
                int code = Ask(host, tcpPort, path, it[2], LiveWaitMs,
                               (nm != null ? "X-PAD-Names: 1\r\n" + (PadLevels.HcOn ? "X-PAD-Levels: 1\r\n" : "") : "") + (chat != null ? "X-PAD-Chat: 1\r\n" : ""),
                               nm != null || chat != null ? 1500 : 0, out answer, out why);
                if (nm != null) nm.Answered(it[1], code, answer);
                if (chat != null && code == 200) chat(answer);
                if (code < 200 || code >= 300) {
                    holdUntil = Ms() + LiveHoldMs;
                    Loader.Log("score feed: a live event not taken - " + why + " (the next ones wait 5 s)");
                }
                while (nm != null && Idle() && nm.Fetch()) { }
                continue;
            }
            for (int n = 1; n <= Tries; n++) {
                int code = Post(it[2], WaitMs, out why);
                if (code >= 200 && code < 300) {
                    Loader.Log("score feed: game " + it[1] + " posted to " + url + " (HTTP " + code + "): " + it[2]);
                    break;
                }
                Loader.Log("score feed: game " + it[1] + " not taken on try " + n + " of " + Tries + " - " + why);
                if (n == Tries) Loader.Log("score feed: game " + it[1] + " DROPPED after " + Tries + " tries");
                else System.Threading.Thread.Sleep(GapMs);
            }
        }
    }
}

// ------------------------------------------------------------------ the players' names (PAD-2467)
// Typed on the app's phone page.  The answer to a live event carries them ({"rev":N,"names":[..],"show":[..],
// "voice":"/names/voice/N/"}; 204: none are set), and each voice is a WAV fetched from the feed's own server at
// <voice><player>.  At each turn the player's name is on the screen for 3.5 s and spoken once.  As pad_mode_runtime.c
// (Spike 2 and 3) does it: an extra ball is not a new turn, a game whose start the app did not answer has no names, and
// player 1's turn waits up to 4 s for that answer.  The feed's thread reads and fetches; the main one shows and speaks.
public class PlayerNames {
    const int TurnMs = 4000, BannerMs = 3500, AgainMs = 5000, VoiceMost = 400000;
    public static PlayerNames On;
    static readonly System.Diagnostics.Stopwatch clock = System.Diagnostics.Stopwatch.StartNew();
    public class Set { public long Rev; public string[] Typed, Plain; public string Voice; public int[] Levels; }
    class Voice { public int Rate; public float[] Data; }     // Data null: this player has none
    readonly object gate = new object();
    readonly string host;
    readonly int port;
    // under the gate
    Set set;
    Dictionary<int, Voice> voices = new Dictionary<int, Voice>();
    long startAt, againAt;                                     // startAt: the game_start still to be answered
    bool waiting;
    // the main thread's
    int last, turn;
    long turnAt, bannerAt;
    bool shown;
    AudioSource src;
    GameObject root;
    CanvasGroup fade;
    TMPro.TextMeshProUGUI who, name;

    PlayerNames(string host, int port) { this.host = host; this.port = port; }

    public static void Make(string host, int port) {
        On = new PlayerNames(host, port);
        Loader.Log("names: shown and spoken when the app has them");
    }

    static long Ms() { return clock.ElapsedMilliseconds; }

    void Forget(string why) {                                  // under the gate
        waiting = false;
        if (set != null) Loader.Log("names: gone - " + why);
        set = null;
        voices = new Dictionary<int, Voice>();
    }

    public void GameStart() {
        last = turn = 0;
        lock (gate) { startAt = Ms(); waiting = true; }
    }

    public void BallStart(int p) {
        if (p == last || p < 1 || p > 4) return;
        last = turn = p; turnAt = Ms(); shown = false;
    }

    // PAD-2690: the handicap that came with the name of player index p (0 = player 1); 0 none, and the operator's holds.
    // None while the start of this game has no answer: the names here may be the last game's.
    public static int Level(int p) {
        var on = On;
        if (on == null || !PadLevels.HcOn) return 0;
        lock (on.gate) return on.set == null || on.waiting || p < 0 || p >= on.set.Levels.Length ? 0 : on.set.Levels[p];
    }

    // A level may still come for the game that just started: what is settled once a ball waits for it
    public static bool Waiting() {
        var on = On;
        if (on == null || !PadLevels.HcOn) return false;
        lock (on.gate) return on.waiting && Ms() - on.startAt <= TurnMs;
    }

    // ,"names":[..] for the players of this game; "" when none of them has a name
    public static string Json(int players) {
        Set s = null;
        if (On != null) lock (On.gate) s = On.set;
        if (s == null) return "";
        var all = Enumerable.Range(0, Math.Max(1, players)).Select(i => i < s.Typed.Length ? s.Typed[i] : "").ToArray();
        return all.All(n => n.Length == 0) ? "" : ",\"names\":[" + string.Join(",", all.Select(n => Feed.Str(n)).ToArray()) + "]";
    }

    // ---- the feed's thread
    public void Answered(string ev, int code, byte[] body) {
        bool start = ev == "game_start";
        lock (gate) {
            if (code < 200 || code >= 300) {
                if (start) Forget("the app did not answer when the game started");
                return;
            }
            if (start) waiting = false;
            var got = code == 200 ? Read(body) : null;
            if (got == null) { Forget("the app has none set"); return; }
            if (set != null && got.Rev == set.Rev && got.Voice == set.Voice) return;
            if (set == null || got.Rev != set.Rev) voices = new Dictionary<int, Voice>();
            set = got;
            againAt = 0;
            Loader.Log("names: " + string.Join(", ", got.Typed.Select(n => "\"" + n + "\"").ToArray()) + " (revision " + got.Rev +
                       (got.Voice.Length > 0 ? ", spoken)" : ")"));
            for (int i = 0; PadLevels.HcOn && i < got.Levels.Length; i++)
                if (got.Levels[i] != 0)
                    Loader.Log("handicap: player " + (i + 1) + " (" + got.Typed[i] + ") at " + PadLevels.Signed(got.Levels[i]) + ", with the name");
        }
    }

    // The answer's body, or null: anything that is not one is no names at all
    public static Set Read(byte[] body) {
        try {
            if (body == null || body.Length < 2 || body.Length > 1500) return null;
            string o = new UTF8Encoding(false, true).GetString(body);
            var rev = System.Text.RegularExpressions.Regex.Match(o, @"^\s*\{.*?(?<!\\)""rev""\s*:\s*(\d{1,15})\s*[,}]",
                                                                System.Text.RegularExpressions.RegexOptions.Singleline);
            var typed = List(o, "names");
            if (!rev.Success || typed == null || typed.All(n => n.Length == 0) || long.Parse(rev.Groups[1].Value) == 0) return null;
            var plain = List(o, "show");
            var v = System.Text.RegularExpressions.Regex.Match(o, @"(?<!\\)""voice""\s*:\s*""(/names/voice/[0-9]+/)""");
            return new Set { Rev = long.Parse(rev.Groups[1].Value), Typed = typed, Voice = v.Success ? v.Groups[1].Value : "",
                             Plain = plain != null && plain.Length == typed.Length ? plain : typed, Levels = ReadLevels(o, typed) };
        } catch (Exception) { return null; }
    }

    // PAD-2690: the list "levels", a whole number for each name, held to -3..3; anything else counts as 0
    static int[] ReadLevels(string o, string[] typed) {
        var m = System.Text.RegularExpressions.Regex.Match(o, @"(?<!\\)""levels""\s*:\s*\[([^\]]*)\]");
        var w = m.Success ? m.Groups[1].Value.Split(',') : new string[0];
        return typed.Select((n, i) => {
            string s = i < w.Length ? w[i].Trim() : "";
            if (n.Length == 0 || !System.Text.RegularExpressions.Regex.IsMatch(s, @"\A-?[0-9]+\z")) return 0;
            int v = s.TrimStart('-', '0').Length > 1 ? 9 : int.Parse(s.TrimStart('-'));
            return s[0] == '-' ? -Math.Min(3, v) : Math.Min(3, v);
        }).ToArray();
    }

    // up to four strings of the list called key, or null when it is no list of strings
    static string[] List(string o, string key) {
        const string One = @"""(?:[^""\\]|\\.)*""";
        var m = System.Text.RegularExpressions.Regex.Match(o, @"(?<!\\)""" + key + @"""\s*:\s*\[\s*(?:(" + One + @")\s*(?:,\s*(" + One + @")\s*)*)?\]");
        if (!m.Success || !m.Groups[1].Success) return null;
        var l = new List<string> { m.Groups[1].Value };
        foreach (System.Text.RegularExpressions.Capture c in m.Groups[2].Captures) l.Add(c.Value);
        return l.Take(4).Select(q => {
            string n = System.Text.RegularExpressions.Regex.Replace(q.Substring(1, q.Length - 2), @"\\(?:u([0-9a-fA-F]{4})|(.))", x =>
                x.Groups[1].Success ? ((char)Convert.ToInt32(x.Groups[1].Value, 16)).ToString() :
                "nrtbf".IndexOf(x.Groups[2].Value, StringComparison.Ordinal) >= 0 ? " " : x.Groups[2].Value).Trim();
            return n.Length > 24 ? n.Substring(0, 24) : n;
        }).ToArray();
    }

    // Fetches the next voice still missing; false when there is none to fetch now
    public bool Fetch() {
        Set s;
        int p = 0;
        lock (gate) {
            s = set;
            if (s == null || s.Voice.Length == 0 || Ms() < againAt) return false;
            for (int i = 0; i < s.Typed.Length && p == 0; i++) if (s.Typed[i].Length > 0 && !voices.ContainsKey(i + 1)) p = i + 1;
        }
        if (p == 0) return false;
        byte[] wav;
        string why;
        int code = Feed.Ask(host, port, s.Voice + p, null, 3000, "", VoiceMost, out wav, out why);
        var v = code == 404 ? new Voice() : code == 200 ? Wave(wav) : null;
        lock (gate) {
            if (set == null || set.Rev != s.Rev) return true;
            if (v == null) {
                againAt = Ms() + AgainMs;
                Loader.Log("names: player " + p + "'s voice did not come (" + why + ") - again in 5 s");
                return false;
            }
            voices[p] = v;
        }
        if (v.Data != null) Loader.Log("names: player " + p + "'s voice is here, " + v.Data.Length * 1000L / v.Rate + " ms");
        return true;
    }

    // 16-bit mono sound at most 3 s long out of a WAV file's bytes, or null
    static Voice Wave(byte[] b) {
        if (b.Length < 44 || Encoding.ASCII.GetString(b, 0, 4) != "RIFF" || Encoding.ASCII.GetString(b, 8, 4) != "WAVE") return null;
        int rate = 0;
        for (long at = 12; at + 8 <= b.Length; ) {
            string id = Encoding.ASCII.GetString(b, (int)at, 4);
            long size = BitConverter.ToUInt32(b, (int)at + 4);
            at += 8;
            if (id == "fmt " && at + 16 <= b.Length) {
                if (BitConverter.ToUInt16(b, (int)at) != 1 || BitConverter.ToUInt16(b, (int)at + 2) != 1 ||
                    BitConverter.ToUInt16(b, (int)at + 14) != 16) return null;
                rate = BitConverter.ToInt32(b, (int)at + 4);
            } else if (id == "data") {
                if (rate < 8000 || rate > 48000) return null;
                int n = (int)Math.Min(Math.Min(size, b.Length - at) / 2, rate * 3L);
                if (n < 1) return null;
                var f = new float[n];
                for (int i = 0; i < n; i++) f[i] = BitConverter.ToInt16(b, (int)at + 2 * i) / 32768f;
                return new Voice { Rate = rate, Data = f };
            }
            at += size + (size & 1);
        }
        return null;
    }

    // ---- the main thread, once a frame
    public void Tick() {
        long now = Ms();
        if (bannerAt != 0) {
            long gone = now - bannerAt;
            if (gone >= BannerMs) { bannerAt = 0; root.SetActive(false); }
            else fade.alpha = Mathf.Clamp01(Mathf.Min((gone + 15) / 200f, (BannerMs - gone) / 400f));
        }
        Set s;
        Voice v = null;
        bool has = false;
        lock (gate) {
            if (waiting && now - startAt > TurnMs) Forget("the app did not answer when the game started");
            if (turn == 0 || waiting) return;
            s = set;
            has = voices.TryGetValue(turn, out v);
        }
        if (now - turnAt > TurnMs || s == null || turn > s.Typed.Length || s.Typed[turn - 1].Length == 0) { turn = 0; return; }
        if (!shown) {
            shown = true;
            Banner(turn, s.Typed[turn - 1], s.Plain[turn - 1]);
            bannerAt = now;
            Loader.Log("names: player " + turn + "'s turn, " + s.Typed[turn - 1]);
        }
        if (!has || PadAccess.Speaking) return;                // not over a score being read out
        if (v.Data != null) {
            Speak(v);
            Loader.Log("names: player " + turn + "'s name is spoken, " + (now - turnAt) + " ms after their turn came");
        }
        turn = 0;
    }

    void Speak(Voice v) {
        Up();
        if (src == null) {
            src = root.transform.parent.gameObject.AddComponent<AudioSource>();
            src.playOnAwake = false; src.spatialBlend = 0f;
        }
        var clip = AudioClip.Create("pad-name", v.Data.Length, 1, v.Rate, false);
        clip.SetData(v.Data, 0);
        AudioSource vc = null;
        try { vc = Glue.VoiceChannel(); } catch (Exception) { }
        if (vc != null) { src.outputAudioMixerGroup = vc.outputAudioMixerGroup; src.volume = Math.Max(vc.volume, 0.2f); }
        if (src.clip != null) UnityEngine.Object.Destroy(src.clip);
        src.clip = clip;
        src.Play();
    }

    void Banner(int p, string typed, string plain) {
        Up();
        var f = Port.Font("");
        foreach (var t in new[] { who, name }) if (f != null && t.font != f) t.font = f;
        who.text = "PLAYER " + p;
        // the game's font may lack an accent: the name without it then
        name.text = "<noparse>" + (name.font == null || name.font.HasCharacters(typed) ? typed : plain).Replace("<", "\u2039") + "</noparse>";
        fade.alpha = 0f;
        root.SetActive(true);
    }

    void Up() {
        if (root != null) return;
        var top = new GameObject("PadNames");                  // stays on: the voice is its own
        UnityEngine.Object.DontDestroyOnLoad(top);
        var c = top.AddComponent<Canvas>();
        c.renderMode = RenderMode.ScreenSpaceOverlay;
        c.sortingOrder = 30001;
        var sc = top.AddComponent<CanvasScaler>();
        sc.uiScaleMode = CanvasScaler.ScaleMode.ScaleWithScreenSize;
        sc.referenceResolution = new Vector2(1920, 1080);
        root = new GameObject("box");
        root.transform.SetParent(top.transform, false);
        root.AddComponent<Image>().color = Panel.Colour("000000f0");
        fade = root.AddComponent<CanvasGroup>();
        var rt = root.GetComponent<RectTransform>();
        rt.anchorMin = new Vector2(0.24f, 0.40f);
        rt.anchorMax = new Vector2(0.76f, 0.66f);
        rt.offsetMin = rt.offsetMax = Vector2.zero;
        who = Line("who", 0.66f, 0.94f, "ffb000");
        name = Line("name", 0.08f, 0.68f, "ffffff");
        root.SetActive(false);
    }

    TMPro.TextMeshProUGUI Line(string n, float y0, float y1, string rgb) {
        var g = new GameObject(n);
        g.transform.SetParent(root.transform, false);
        var rt = g.AddComponent<RectTransform>();
        rt.anchorMin = new Vector2(0.04f, y0);
        rt.anchorMax = new Vector2(0.96f, y1);
        rt.offsetMin = rt.offsetMax = Vector2.zero;
        var t = g.AddComponent<TMPro.TextMeshProUGUI>();
        t.alignment = TMPro.TextAlignmentOptions.Center;
        t.enableAutoSizing = true;
        t.fontSizeMin = 10;
        t.fontSizeMax = 200;
        t.enableWordWrapping = false;
        t.color = Panel.Colour(rgb);
        return t;
    }
}

// ------------------------------------------------------------------ mode boards (PAD-2293)
// A mode a group shares can have a board: a page on a server of the group's own (pinball_decryptor/mode_board_server.py)
// that ranks each machine by its best run.  scorefeed.cfg has a line for each board this machine joined:
//   board <http://a.b.c.d[:port][/path]>|<board id>|<the machine's key>|<the mode's rules>|<machine>|<mode>
// At a game's end each board whose mode was played gets one signed post, apart from the feed's report.  The contract is
// tools/jjp_emu/mode_board.h's.  The key is never sent and never logged.
//
// PAD-2629: a board can be a challenge of the week, modes that take turns, a week each (WeekRun, below):
//   weekly <board id>|<the week it began>|<how many modes take turns>
//   weekmode <board id>|<which turn, from 0>|<the mode's rules>|<mode>
public class Boards {
    const int Max = 4, Tries = 3, GapMs = 10000, WaitMs = 5000;
    const long PointsMax = 10000000000000L;
    const int SecondsMax = 86400;
    public static Boards On;
    class Board {
        public string Url, Host, Path, Id, Rules, Machine, Mode; public int Port; public byte[] Key;
        public int First, N, Week; public string[] Turn, TurnRules;                 // PAD-2629: N 0: no weekly one
        public List<Top> Tops = new List<Top>(); public long Due;
    }
    class Top { public int Week; public long Points; public string Who, Mode;
        public string Line { get { return Week + "|" + Num(Points) + "|" + Who + "|" + Mode; } } }
    class Best { public long Points; public bool Won; public int Seconds; }
    class Item { public Board To; public int Game; public string Mode, Body; }
    readonly List<Board> list = new List<Board>();
    readonly Dictionary<string, Best> best = new Dictionary<string, Best>();      // "board id/player": this game's best runs
    readonly List<Item> queue = new List<Item>();
    readonly object gate = new object();
    readonly long[] scores = new long[4];
    string title = "Spooky game", port = "";
    int games, players, said;
    bool inGame;

    // What follows "board " on a line -> the board, or null and what is wrong with it (never the key)
    static Board Line(string text, out string why) {
        var p = text.Split(new[] { '|' }, 6);
        why = "the line is not one the app writes";
        if (p.Length != 6 || p.Any(x => x.Length == 0)) return null;
        why = "its id, rules or key is not one";
        if (!Hex(p[1], 16) || !Hex(p[2], 64) || !Hex(p[3], 16)) return null;
        why = "its address is not an http:// one with an IPv4 server";
        var m = System.Text.RegularExpressions.Regex.Match(p[0],
            @"^http://(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})(?::(\d{1,5}))?(/\S*)?$");
        if (!m.Success) return null;
        for (int i = 1; i <= 4; i++) if (int.Parse(m.Groups[i].Value) > 255) return null;
        int tp = m.Groups[5].Success ? int.Parse(m.Groups[5].Value) : 80;
        if (tp <= 0 || tp > 65535) return null;
        var key = new byte[32];
        for (int i = 0; i < 32; i++) key[i] = Convert.ToByte(p[2].Substring(2 * i, 2), 16);
        why = "";
        return new Board { Url = p[0], Host = m.Groups[1].Value + "." + m.Groups[2].Value + "." + m.Groups[3].Value + "." +
            m.Groups[4].Value, Port = tp, Path = m.Groups[6].Success && m.Groups[6].Value.Length > 0 ? m.Groups[6].Value : "/",
            Id = p[1], Key = key, Rules = p[3], Machine = p[4], Mode = p[5] };
    }

    static bool Hex(string v, int n) { return v.Length == n && v.All(c => (c >= '0' && c <= '9') || (c >= 'a' && c <= 'f')); }

    public static void Make(string dir) {
        try {
            string p = Path.Combine(dir, "scorefeed.cfg");
            if (!System.IO.File.Exists(p)) return;
            var b = new Boards();
            foreach (var raw in System.IO.File.ReadAllLines(p)) {
                string ln = raw.Trim(), why = "a machine is on up to " + Max + " boards";
                if (ln.StartsWith("title ", StringComparison.Ordinal)) b.title = ln.Substring(6).Trim();
                else if (ln.StartsWith("port ", StringComparison.Ordinal)) b.port = ln.Substring(5).Trim();
                bool turn = ln.StartsWith("weekmode ", StringComparison.Ordinal);
                if (turn || ln.StartsWith("weekly ", StringComparison.Ordinal)) {
                    why = b.WeekLine(turn, ln.Substring(turn ? 9 : 7));
                    if (why.Length > 0) Loader.Log("mode boards: a " + (turn ? "weekmode" : "weekly") + " line was left out - " + why);
                }
                if (!ln.StartsWith("board ", StringComparison.Ordinal)) continue;
                var one = b.list.Count < Max ? Line(ln.Substring(6).Trim(), out why) : null;
                if (one == null) { Loader.Log("mode boards: a board line was left out - " + why); continue; }
                b.list.Add(one);
            }
            if (b.list.Count == 0) return;
            foreach (var one in b.list.Where(x => x.N == 0))
                Loader.Log("mode boards: runs of \"" + one.Mode + "\" are posted to " + one.Url + " as \"" + one.Machine + "\"");
            On = b;
            new System.Threading.Thread(b.Run) { IsBackground = true, Name = "pad-mode-boards" }.Start();
            b.WeekStart();
        } catch (Exception e) { Loader.Log("mode boards: " + e.Message); }
    }

    // ------------------------------------------------------------------ what the game does (main thread)
    public void GameStart() {
        lock (weekly) inGame = true;                                 // PAD-2629: the week stands still from here
        games++; players = 1;
        best.Clear();
        for (int i = 0; i < 4; i++) scores[i] = 0;
    }

    public void Read() {
        if (!inGame) return;
        try {
            if (!Glue.HasPlayers()) return;
            int pl = Glue.Player();
            if (pl < 0 || pl > 3) return;
            if (pl + 1 > players) players = pl + 1;
            scores[pl] = Math.Max(scores[pl], Glue.PlayerScore());
        } catch (Exception) { }
    }

    // A run of mode m ended: its player's best of the game is kept for the board the mode is on
    public void Result(CMode m, bool won) {
        try {
            int p = m.RunPlayer, h, d;
            if (!inGame || p < 0 || p > 3 || !list.Any(x => x.Mode == m.Name)) return;
            PadLevels.Of(p, out h, out d);
            if (h != 0 || d != 2) {
                if (said != games)
                    Loader.Log("mode boards: player " + (p + 1) + "'s run of " + m.Name + " does not count - " +
                               (h != 0 ? "the player has a handicap" : "Custom Mode Difficulty is not Medium"));
                said = games;
                return;
            }
            var r = new Best { Points = Math.Max(0, Math.Min(PointsMax, (long)m.Total)), Won = won,
                Seconds = Math.Max(0, Math.Min(SecondsMax, (int)(PadTime.Now - m.StartedAt))) };
            bool top = false;
            foreach (var b in list) {      // every board it is on: two groups can share one mode
                if (b.Mode != m.Name) continue;
                Best old;
                string k = b.Id + "/" + (p + 1);
                if (best.TryGetValue(k, out old) && (r.Points < old.Points || (r.Points == old.Points && (old.Won || !won)))) continue;
                best[k] = r;
                top = true;
            }
            if (top) Loader.Log("mode boards: player " + (p + 1) + "'s best run of " + m.Name + " this game: " + r.Points + ", " +
                       r.Seconds + " s" + (won ? ", won" : ""));
        } catch (Exception e) { Loader.Log("mode boards: " + e.Message); }
    }

    public void GameEnd() {
        if (!inGame) return;
        Read();
        lock (weekly) { Over(); inGame = false; }
    }

    void Over() {
        if (best.Count == 0 || Practice.Game != null) return;      // PAD-2132: a practice game's runs are nobody's
        // a challenge game's own rules leave the custom mode as it is, so its runs count: "standard" to the board
        string type = PadLevels.CpGame != 0 ? "competition" : Feed.GameType(null, Coop.Game, players);
        if (type == "cooperation" || type == "team") {
            Loader.Log("mode boards: game " + games + " was a " + type + " game - its runs are not for a board");
            return;
        }
        string run = Guid.NewGuid().ToString("N");      // this game's own id
        foreach (var b in list) {
            string body = Json(b, type, run);
            if (body == null) continue;
            lock (gate) {
                if (queue.Count >= 16) { Loader.Log("mode boards: game " + games + " DROPPED - 16 posts wait already"); continue; }
                queue.Add(new Item { To = b, Mode = b.Mode, Game = games, Body = body });
                unsent++; unsentAt = Ms();
                System.Threading.Monitor.Pulse(gate);
            }
        }
    }

    static string Num(long v) { return v.ToString(CultureInfo.InvariantCulture); }

    string Json(Board b, string type, string run) {
        var res = new List<string>();
        int n = players;
        for (int p = 1; p <= 4; p++) {
            Best r;
            if (!best.TryGetValue(b.Id + "/" + p, out r)) continue;
            n = Math.Max(n, p);
            res.Add("{\"player\":" + p + ",\"points\":" + Num(r.Points) + ",\"won\":" + (r.Won ? "true" : "false") +
                    ",\"seconds\":" + r.Seconds + "}");
        }
        if (res.Count == 0) return null;
        long t = (long)(DateTime.UtcNow - new DateTime(1970, 1, 1)).TotalSeconds;
        return "{\"source\":\"PAD mode board\",\"v\":1,\"board\":\"" + b.Id + "\",\"machine\":" + Feed.Str(b.Machine) +
               ",\"rules\":\"" + b.Rules + "\"," + (b.N > 0 ? "\"week\":" + b.Week + "," : "") + "\"mode\":" + Feed.Str(b.Mode) + ",\"game\":" + Feed.Str(title) + ",\"port\":" +
               Feed.Str(port) + ",\"game_number\":" + games + ",\"game_type\":\"" + type + "\",\"time\":" +
               Num(t > 1000000000 ? t : 0) + ",\"run\":\"" + run + "\",\"scores\":[" +
               string.Join(",", scores.Take(n).Select(Num).ToArray()) + "],\"results\":[" + string.Join(",", res.ToArray()) + "]}";
    }

    // ------------------------------------------------------------------ what it posts (its own thread)
    // The hex HMAC-SHA256 of body under a 32-byte key (RFC 2104), on SHA256Managed: a game's mscorlib always has that
    public static string Sign(byte[] key, byte[] body) {
        var a = new byte[64 + body.Length];
        var b = new byte[96];
        for (int i = 0; i < 64; i++) {
            byte k = i < key.Length ? key[i] : (byte)0;
            a[i] = (byte)(k ^ 0x36);
            b[i] = (byte)(k ^ 0x5c);
        }
        Buffer.BlockCopy(body, 0, a, 64, body.Length);
        using (var sha = new System.Security.Cryptography.SHA256Managed()) {
            Buffer.BlockCopy(sha.ComputeHash(a), 0, b, 64, 32);
            var o = new StringBuilder();
            foreach (byte x in sha.ComputeHash(b)) o.Append(x.ToString("x2"));
            return o.ToString();
        }
    }

    static string Why(int code, string why) {
        return code == 0 ? why : code == 403 ? "the board does not know this machine or its key" :
               code == 409 ? "this copy of the mode has other rules than the board's" :
               code == 422 ? "the run does not count on this board" : code == 429 ? "too many posts at once" :
               "the server refused it";
    }

    // Up to 3 tries: a server that said no is not asked again, one that is not there (or busy) is
    void Run() {
        while (true) {
            Item it;
            lock (gate) {
                while (queue.Count == 0) System.Threading.Monitor.Wait(gate);
                it = queue[0]; queue.RemoveAt(0);
            }
            for (int n = 1; n <= Tries; n++) {
                string why;
                int code = 0;
                try {
                    code = Feed.Post(it.To.Host, it.To.Port, it.To.Path, it.Body, WaitMs,
                                     Sign(it.To.Key, Encoding.UTF8.GetBytes(it.Body)), out why);
                } catch (Exception e) { why = e.Message; }
                if (code >= 200 && code < 300) {
                    Loader.Log("mode boards: game " + it.Game + " posted to the board of " + it.Mode + " at " + it.To.Url +
                               " (HTTP " + code + "): " + it.Body);
                    lock (weekly) it.To.Due = Ms();                  // its leader may be another now
                    break;
                }
                bool again = n < Tries && (code == 0 || code >= 500 || code == 429);
                Loader.Log("mode boards: game " + it.Game + " not taken by the board of " + it.Mode + " on try " + n + " of " +
                           Tries + " - " + Why(code, why) + " (HTTP " + code + ")" + (again ? "" : " - DROPPED"));
                if (!again) break;
                System.Threading.Thread.Sleep(GapMs);
            }
            lock (gate) { unsent--; unsentAt = Ms(); }
        }
    }

    // ------------------------------------------------------------------ the challenge of the week (PAD-2629)
    // As tools/jjp_emu/jjp_week.h has it: which week it is, whose turn that makes it, what the board's server says of it
    // (GET .../board/<id>/week.txt) and the words of the attract card.  The week turns on Monday 00:00 by the machine's own
    // clock, never during a game, while a run is on its way, or under an open start menu.  A clock never set, or over a day
    // and a half off, is put right by the server's time (for this alone).
    const int WeekModes = 12, WeekTops = 4, WeekWaitMs = 3000;       // (Feed.Ask takes twice its wait at most)
    const long EveryMs = 600000, RetryMs = 60000, UnsentMs = 300000, SkewMost = 129600;
    public static int LookMs = 2000;
    public static string KeepIn = "";                                // the folder its scores are kept in
    public static Func<bool> MenuOpen = () => false;
    public static Func<DateTime> Clock = () => DateTime.UtcNow;
    readonly object weekly = new object();
    readonly System.Diagnostics.Stopwatch clock = System.Diagnostics.Stopwatch.StartNew();
    int unsent, week = -1;                                           // week 0: nobody knows
    long unsentAt, lookAt, wallMs, skew, wall;
    bool wallOk, skewOk, skewed, trouble;
    string keep = "";

    long Ms() { return clock.ElapsedMilliseconds; }

    static bool Int(string v, int most, out long n) {
        n = 0;
        return v.Length > 0 && v.Length <= most && v.All(c => c >= '0' && c <= '9') && long.TryParse(v, out n);
    }

    // What follows "weekly " / "weekmode " on a line, put on the last board kept: "" or what is wrong with it
    string WeekLine(bool turn, string text) {
        var p = text.Split(new[] { '|' }, turn ? 4 : 3).Select(x => x.Trim()).ToArray();
        var b = list.Count > 0 && list[list.Count - 1].Id == p[0] ? list[list.Count - 1] : null;
        long i, n;
        if (!turn) {
            if (b == null) return "its board is not on the line before";
            if (p.Length != 3 || !Int(p[1], 6, out i) || !Int(p[2], 2, out n) || i < 1 || n < 2 || n > WeekModes)
                return "the line is not one the app writes";
            b.First = (int)i; b.N = (int)n; b.Week = 0;
            b.Turn = new string[b.N]; b.TurnRules = new string[b.N];
            b.Mode = "";                                             // nothing counts until the week is known
            return "";
        }
        if (b == null || b.N == 0) return "its board is not a weekly one";
        if (p.Length != 4 || !Int(p[1], 2, out i) || i >= b.N || !Hex(p[2], 16) || p[3].Length == 0)
            return "the line is not one the app writes";
        b.Turn[i] = p[3]; b.TurnRules[i] = p[2];
        return "";
    }

    // What a card can letter: capitals, digits and the plain signs
    static string Words(string v, int most) {
        v = new string(v.Where(c => c >= ' ' && c <= '~').ToArray()).ToUpperInvariant().Trim();
        return (v.Length > most ? v.Substring(0, most) : v).Trim();
    }

    static Top TopOf(string text) {                                  // "<week>|<points>|<machine>|<mode>", or null
        var p = text.Split(new[] { '|' }, 4);
        long w, n;
        if (p.Length != 4 || !Int(p[0], 6, out w) || !Int(p[1], 18, out n) || w < 1 || Words(p[2], 20).Length == 0) return null;
        return new Top { Week = (int)w, Points = n, Who = Words(p[2], 20), Mode = Words(p[3], 39) };
    }

    static string Key(string name) { return (name.Length > 39 ? name.Substring(0, 39) : name).ToUpperInvariant(); }

    void WeekStart() {
        if (!list.Any(b => b.N > 0)) return;
        keep = Path.Combine(KeepIn, "pad_weekly.txt");
        try {                                                        // the last answer: a machine without its network still shows it
            if (System.IO.File.Exists(keep)) foreach (var ln in System.IO.File.ReadAllLines(keep)) {
                var t = ln.Length > 17 ? TopOf(ln.Substring(17)) : null;
                var b = list.FirstOrDefault(x => x.N > 0 && ln.StartsWith(x.Id + " ", StringComparison.Ordinal));
                if (t != null && b != null && b.Tops.Count < WeekTops) b.Tops.Add(t);
            }
        } catch (Exception e) { Loader.Log("weekly challenge: " + keep + " could not be read (" + e.Message + ")"); }
        Loader.Log("weekly challenge: on - the leader and last week's winner are shown between games");
        new System.Threading.Thread(WeekRun) { IsBackground = true, Name = "pad-weekly" }.Start();
    }

    void WeekRun() {
        for (;; System.Threading.Thread.Sleep(Math.Min(500, LookMs))) {
            try { WeekTick(); } catch (Exception e) { Loader.Log("weekly challenge: " + e.Message); }
        }
    }

    void WeekTick() {
        if (inGame) return;
        long now = Ms();
        if (week < 0 || now - lookAt >= LookMs) {
            bool wait;
            lock (gate) wait = unsent > 0 && now - unsentAt < UnsentMs;
            if (!wait && !MenuOpen()) lock (weekly) if (!inGame) { lookAt = now; Look(now); }
        }
        Board due;
        lock (weekly) due = list.FirstOrDefault(b => b.N > 0 && now >= b.Due);
        if (due != null) AskWeek(due);
    }

    static readonly DateTime Epoch = new DateTime(1970, 1, 1, 0, 0, 0, DateTimeKind.Utc);

    // The week it is, 0 when nobody knows
    int WeekNow(long ms) {
        long at = (long)(Clock() - Epoch).TotalSeconds;
        if (wallOk) {                                                // the clock was put forward or back: the server's say is old
            long moved = at - wall - (ms - wallMs) / 1000;
            if (Math.Abs(moved) > 3600) {
                Loader.Log("weekly challenge: the machine's clock moved by " + moved + " seconds");
                skewOk = false;
                foreach (var b in list) b.Due = 0;
            }
        }
        wall = at; wallMs = ms; wallOk = true;
        bool set = Epoch.AddSeconds(at).ToLocalTime().Year >= 2024, was = skewed;
        skewed = skewOk && (!set || Math.Abs(skew) > SkewMost);
        if (skewed != was)
            Loader.Log(skewed ? "weekly challenge: the machine's clock is " + skew + " seconds off the server's - the week goes by the server's"
                              : "weekly challenge: the week goes by the machine's clock (" + skew + " seconds off the server's)");
        if (!skewed && !set) return 0;
        var local = Epoch.AddSeconds(at + (skewed ? skew : 0)).ToLocalTime();
        return local.Year < 2024 ? 0 : ((int)(local.Date - Epoch.Date).TotalDays + 3) / 7;
    }

    void Look(long ms) {
        int w = WeekNow(ms);
        if (w == week) return;
        week = w;
        if (w == 0) Loader.Log("weekly challenge: the machine's clock was never set - every mode is offered and none counts until the " +
                               "board's server answers");
        foreach (var b in list.Where(x => x.N > 0)) {
            b.Week = w; b.Mode = ""; b.Due = 0;
            if (w == 0) continue;
            int turn = ((w - b.First) % b.N + b.N) % b.N;
            if (b.Turn[turn] != null) { b.Mode = b.Turn[turn]; b.Rules = b.TurnRules[turn]; }
            Loader.Log("weekly challenge: week " + w + " has " + (b.Mode.Length > 0 ? b.Mode : "a mode this machine does not have") +
                       " (turn " + (turn + 1) + " of " + b.N + "), its best run goes to http://" + b.Host + ":" + b.Port + " as " + b.Machine);
            var won = b.Tops.FirstOrDefault(t => t.Week == w - 1);
            if (won != null) Loader.Log("weekly challenge: last week's winner is " + won.Who + " with " + Num(won.Points));
        }
    }

    void AskWeek(Board b) {
        byte[] got = null;
        string why = null, said;
        int code = 0;
        try {
            code = Feed.Ask(b.Host, b.Port, b.Path.Substring(0, b.Path.LastIndexOf('/') + 1) + "board/" + b.Id + "/week.txt", null,
                            WeekWaitMs, "", 2048, out got, out said);
        } catch (Exception) { }
        var tops = new List<Top>();
        long when = 0;
        if (code == 404) why = "it does not keep this board";
        else if (code == 0) why = "it did not answer";
        else if (code != 200) why = "it refused";
        else if (got == null || got.Length == 0) why = "half an answer";
        else {
            var lines = Encoding.ASCII.GetString(got).Split('\n').Select(x => x.TrimEnd('\r')).ToArray();
            var m = System.Text.RegularExpressions.Regex.Match(lines[0], @"^PADWEEK1 \d{1,6}\|(\d{1,10})$");
            if (m.Success) when = long.Parse(m.Groups[1].Value);
            if (when < 1 || when > 0x7fffffff) why = "the answer is no week's scores";
            tops = lines.Where(x => x.StartsWith("top ", StringComparison.Ordinal)).Select(x => TopOf(x.Substring(4)))
                        .Where(t => t != null).Take(WeekTops).ToList();
        }
        lock (weekly) {
            if (why != null) {
                b.Due = Ms() + RetryMs;
                if (!trouble) Loader.Log("weekly challenge: http://" + b.Host + ":" + b.Port + " gave no scores - " + why);
                trouble = true;
                return;
            }
            trouble = false;
            b.Due = Ms() + EveryMs;
            skew = when - (long)(Clock() - Epoch).TotalSeconds; skewOk = true;
            if (tops.Select(t => t.Line).SequenceEqual(b.Tops.Select(t => t.Line))) return;
            b.Tops = tops;
            foreach (var t in tops)
                Loader.Log("weekly challenge: week " + t.Week + "'s best is " + t.Who + " with " + Num(t.Points) + ", " + t.Mode);
            try {
                System.IO.File.WriteAllText(keep + ".new", string.Concat(list.Where(x => x.N > 0).SelectMany(
                    x => x.Tops.Select(t => x.Id + " " + t.Line + "\n")).ToArray()));
                if (System.IO.File.Exists(keep)) System.IO.File.Replace(keep + ".new", keep, null);
                else System.IO.File.Move(keep + ".new", keep);
            } catch (Exception) { Loader.Log("weekly challenge: " + keep + " could not be written"); }
        }
    }

    // Why the mode of this name may not start now: another mode has the week; null when it may
    public static string Hold(string name) {
        if (On == null || string.IsNullOrEmpty(name)) return null;
        bool waits = false;
        lock (On.weekly) foreach (var b in On.list) {
            if (b.N == 0 || b.Week == 0) continue;
            if (b.Mode.Length > 0 && Key(b.Mode) == Key(name)) return null;
            waits = waits || b.Turn.Any(t => t != null && Key(t) == Key(name));
        }
        return waits ? "it waits for its week" : null;
    }

    // The attract cards: one a weekly board.  This week's mode and its leader, then last week's winner; no lines while
    // the week is not known.
    public static int Cards { get { return On == null ? 0 : On.list.Count(b => b.N > 0); } }
    public static string[] Card(int k) {
        var o = new List<string>();
        if (On == null) return o.ToArray();
        lock (On.weekly) {
            var b = On.list.Where(x => x.N > 0).ElementAtOrDefault(k);
            if (b == null || On.week <= 0) return o.ToArray();
            Top t = b.Tops.FirstOrDefault(x => x.Week == On.week), won = b.Tops.FirstOrDefault(x => x.Week == On.week - 1);
            string mode = b.Mode.Length > 0 ? b.Mode : t != null ? t.Mode : "";
            if (mode.Length > 0) {
                o.Add("THIS WEEK: " + Words(mode, 39));
                o.Add(t == null ? "NO SCORE YET" : t.Who + "  " + t.Points.ToString("N0", CultureInfo.InvariantCulture));
            }
            if (won != null) { o.Add("LAST WEEK'S WINNER"); o.Add(won.Who + "  " + won.Points.ToString("N0", CultureInfo.InvariantCulture)); }
        }
        return o.ToArray();
    }
}

// ---------------------------------------------------------------- the champions' photos (PAD-2466)
// The app keeps a photo of whoever set a high score, taken on a phone on its page.  Between games this asks it for the
// title's photos every 15 s and shows them one at a time, as whole pictures it made for this screen; the game's own new
// high scores are told to it so the phone can offer to take one.  Protocol: core/champion_photos.py.
// The asking and what a high score is, with nothing of Unity in it; every request on its own thread.
public class PhotoApp {
    public const int ListMs = 15000, WaitMs = 6000, RetryMs = 3000, HoldMs = 600000, MostIds = 64, MostBytes = 8 << 20;
    static readonly System.Diagnostics.Stopwatch clock = System.Diagnostics.Stopwatch.StartNew();
    public static long Ms() { return clock.ElapsedMilliseconds; }

    public class Got { public string Id; public byte[] Data; }
    class Said { public string Body, Label; public long At; }
    readonly string host, path, title, size;
    readonly int port;
    readonly bool table;
    readonly object gate = new object();
    readonly List<Said> says = new List<Said>();
    readonly HashSet<string> bad = new HashSet<string>();
    List<string> ids = new List<string>();
    string rev = "", fresh, want;
    Got got;
    bool app, heard, between;
    long listAt = -ListMs, sayAt, picAt;
    int sayTries, picTries;

    public PhotoApp(string host, int port, string path, string title, bool table, string size) {
        this.host = host; this.port = port; this.path = path; this.title = title; this.table = table; this.size = size;
        new System.Threading.Thread(Run) { IsBackground = true, Name = "pad-photos" }.Start();
    }

    // ---- main thread: never waits for the network
    // the photos the app has now, newest first (never changed in place); just: one it did not have before, once
    public List<string> Ids(out string just) { lock (gate) { just = fresh; fresh = null; return ids; } }
    // nothing is asked while a game is played
    public void Between(bool on) { lock (gate) { if (on == between) return; between = on; System.Threading.Monitor.Pulse(gate); } }
    // the picture wanted next, null for none; its bytes once they are here, once
    public Got Want(string id) {
        lock (gate) {
            if (id != want) { want = id; got = null; picTries = 0; picAt = 0; System.Threading.Monitor.Pulse(gate); }
            var g = got;
            got = null;
            if (g != null) want = null;
            return g;
        }
    }
    public bool Bad(string id) { lock (gate) return bad.Contains(id); }
    public void SetBad(string id) { lock (gate) bad.Add(id); }

    public void Say(int number, int player, string initials, long score) {
        string body = "{\"source\":\"PAD score feed\",\"v\":1,\"event\":\"high_score\",\"game\":" + Feed.Str(title) +
            ",\"game_number\":" + number + ",\"player\":" + player + ",\"initials\":" + Feed.Str(initials) + ",\"score\":" + score + "}";
        lock (gate) {
            if (says.Count >= 8) says.RemoveAt(0);
            says.Add(new Said { Body = body, Label = "player " + player + "'s high score, " + initials + ",", At = Ms() });
            System.Threading.Monitor.Pulse(gate);
        }
    }

    // "PADPHOTOS1 <rev> <count>", then an id a line; null when it is no such list
    public static List<string> Read(byte[] b, out string rev) {
        rev = "";
        if (b == null) return null;
        var ln = Encoding.ASCII.GetString(b).Split('\n');
        var h = ln[0].Trim().Split(' ');
        int n;
        if (h.Length != 3 || h[0] != "PADPHOTOS1" || h[1].Length == 0 || !int.TryParse(h[2], NumberStyles.None,
            CultureInfo.InvariantCulture, out n) || n > 100000) return null;
        var r = new List<string>();
        for (int i = 1; i < ln.Length && r.Count < Math.Min(n, MostIds); i++) {
            string id = ln[i].Trim();
            if (id.Length == 0) continue;
            if (id.Length != 12 || !id.All(c => (c >= '0' && c <= '9') || (c >= 'a' && c <= 'f'))) return null;
            r.Add(id);
        }
        if (r.Count < Math.Min(n, MostIds)) return null;           // half a list
        rev = h[1];
        return r;
    }

    public static string Clean(string name) { return (name ?? "").Trim(' ', '_', '\0'); }

    // A row of the game's table that was not in it before the game, with a name the player put in, at the score a player
    // finished with: {player from 1, name, score}.  house: names the game gives by itself; one of those counts only when
    // its first letters were seen going in (typed).  done: the players already told
    public static List<KeyValuePair<int, KeyValuePair<string, long>>> Fresh(List<KeyValuePair<string, long>> before,
            List<KeyValuePair<string, long>> now, IList<long> finals, ICollection<string> house, ICollection<string> typed,
            ICollection<int> done) {
        var res = new List<KeyValuePair<int, KeyValuePair<string, long>>>();
        var old = new List<KeyValuePair<string, long>>(before);
        foreach (var row in now) {
            int at = old.FindIndex(o => o.Value == row.Value && Clean(o.Key) == Clean(row.Key));
            if (at >= 0) { old.RemoveAt(at); continue; }
            string name = Clean(row.Key);
            if (name.Length == 0 || row.Value <= 0) continue;
            if (house.Contains(name) && !typed.Any(t => t.Length > 0 && t.Length < name.Length &&
                t.Length >= Math.Min(2, name.Length - 1) && name.StartsWith(t, StringComparison.Ordinal))) continue;
            for (int i = 0; i < finals.Count; i++) {
                int p = i + 1;
                if (finals[i] != row.Value || done.Contains(p) || res.Any(r => r.Key == p)) continue;
                res.Add(new KeyValuePair<int, KeyValuePair<string, long>>(p, new KeyValuePair<string, long>(name, row.Value)));
                break;
            }
        }
        return res;
    }

    // ---- its own thread
    void Run() {
        while (true) {
            try {
                Said say = null;
                string pic = null;
                bool list = false;
                lock (gate) {
                    long t = Ms();
                    if (says.Count > 0 && t - says[0].At > HoldMs) {
                        says.RemoveAt(0); sayTries = 0;
                        Loader.Log("photos: a high score could not be sent - the app was not there");
                    }
                    if (app && says.Count > 0 && t >= sayAt) say = says[0];
                    else if (between && t - listAt >= ListMs) list = true;
                    else if (between && app && want != null && got == null && t >= picAt) pic = want;
                    else { System.Threading.Monitor.Wait(gate, 250); continue; }
                }
                if (say != null) Tell(say);
                else if (list) List();
                else Picture(pic);
            } catch (System.Threading.ThreadAbortException) { return;      // the game closes
            } catch (Exception e) {
                Loader.Log("photos: " + e.Message);
                System.Threading.Thread.Sleep(ListMs);
            }
        }
    }

    // no app, or its page is off: nothing of it stays up
    void Gone(string why) {
        bool was;
        lock (gate) { was = app || ids.Count > 0; app = heard = false; rev = ""; ids = new List<string>(); fresh = want = null; got = null; }
        if (was) Loader.Log("photos: none now - " + why);
    }

    static string Why(int code, string why) {
        return code != 0 ? "the app did not take it (" + why + ")" : why.StartsWith("no HTTP", StringComparison.Ordinal) ?
            "the app did not answer" : "the app could not be reached";
    }

    void List() {
        byte[] b; string why, r;
        int code = Feed.Ask(host, port, "/champions?game=" + Uri.EscapeDataString(title) + "&scores=" + (table ? "table" : "ask"),
                            null, WaitMs, "", 8192, out b, out why);
        lock (gate) listAt = Ms();
        if (code != 200) { Gone(code == 404 ? "the app's phone page is off" : code != 0 ? "the app gave no list" : Why(0, why)); return; }
        var now = Read(b, out r);
        if (now == null) { Gone("the answer is no list of photos"); return; }
        bool first; string just = null;
        lock (gate) {
            first = !app;
            app = true;
            if (heard && r == rev) return;
            if (heard) just = now.FirstOrDefault(i => !ids.Contains(i));
            if (just != null) fresh = just;
            bad.RemoveWhere(i => !now.Contains(i));
            ids = now; rev = r; heard = true;
        }
        if (first) Loader.Log("photos: the app has " + now.Count + " for this game" + (table ? "; new high scores are told to it" :
                              "; the phone asks for the initials"));
        if (just != null) Loader.Log("photos: a new one, " + just);
    }

    void Picture(string id) {
        byte[] b; string why;
        int code = Feed.Ask(host, port, "/champions/" + id + "/" + size + ".jpg", null, WaitMs, "", MostBytes, out b, out why);
        bool failed = false;
        lock (gate) {
            if (id != want) return;                                // another is wanted by now
            if (code == 200 && b.Length > 0) { got = new Got { Id = id, Data = b }; return; }
            picAt = Ms() + RetryMs;
            if (code == 404) { listAt = -ListMs; picTries = 0; }   // removed between the list and now
            else if (++picTries >= 3) { bad.Add(id); want = null; failed = true; }
        }
        if (failed) Loader.Log("photos: " + id + " could not be fetched - " + (code == 200 ? "half a picture" : Why(code, why)));
    }

    void Tell(Said it) {
        string why;
        int code = Feed.Post(host, port, path, it.Body, WaitMs, null, out why);
        bool ok = code >= 200 && code < 300;
        lock (gate) {
            sayAt = Ms() + RetryMs;
            if (code == 0 && ++sayTries < 3) return;
            if (code == 0) { app = heard = false; sayTries = 0; listAt = Ms(); return; }     // away: kept until it answers again
            if (!ok && ++sayTries < 3) return;
            says.Remove(it); sayTries = 0;
        }
        Loader.Log(ok ? "photos: " + it.Label + " is told to the app" : "photos: a high score could not be sent - " + Why(code, why));
    }
}

// The photo on the screen, and the game's own table (Glue.HighScores), on the main thread
public class Photos {
    const int ShowMs = 7000, EveryMs = 45000, QuietMs = 15000, FadeMs = 450, TableMs = 30000;
    public static Photos On;
    public static bool Up { get { return On != null && On.showAt >= 0; } }
    PhotoApp app;
    readonly List<int> buttons = new List<int>();
    readonly HashSet<int> down = new HashSet<int>();
    bool ready, wasAttract, inGame, practice, watch;
    long readyAt = -1, dueAt, quietAt = -QuietMs, showAt = -1, readAt, endAt;
    int turn, shows, number;
    string have, next;                       // the photo whose picture is made; the one just taken, shown before the others
    Texture2D tex;
    GameObject root;
    CanvasGroup fade;
    // the table before the game, the players' scores, what was typed, who was told
    List<KeyValuePair<string, long>> before = new List<KeyValuePair<string, long>>();
    readonly List<KeyValuePair<string, long>> now = new List<KeyValuePair<string, long>>();
    List<long> finals = new List<long>();
    readonly HashSet<string> typed = new HashSet<string>();
    readonly HashSet<int> told = new HashSet<int>();

    public static void Make() {
        if (Feed.On == null || Feed.On.PostPath != "/scores") return;       // no feed, or somebody's own server
        On = new Photos();
    }

    static bool Read(List<KeyValuePair<string, long>> into) {
        into.Clear();
        try { return Glue.HighScores(into) && into.Count > 0; } catch (Exception) { return false; }
    }

    // once the game's table is there (or will not be)
    bool Arm(long t) {
        if (readyAt < 0) {
            readyAt = t;
            foreach (var s in Glue.Switches()) {
                string low = ((s.Sym ?? "") + " " + (s.Label ?? "")).ToLowerInvariant();
                if (low.Contains("eos") || low.Contains("sling")) continue;
                if (new[] { "flipper", "button", "start", "action", "launch", "service", "menu", "enter", "select", "volume", "door",
                            "exit", "coin" }.Any(x => low.Contains(x)) && !buttons.Contains(s.Num)) buttons.Add(s.Num);
            }
            foreach (int b in buttons) if (Glue.SwitchHeld(b)) down.Add(b);
        }
        bool table = Read(now);
        if (!table && t - readyAt < TableMs) return false;
        int w = Math.Max(128, Math.Min(1920, Screen.width)), h = Math.Max(32, Math.Min(1080, Screen.height));
        app = new PhotoApp(Feed.On.Host, Feed.On.TcpPort, Feed.On.PostPath, Feed.On.Title, table, w + "x" + h);
        Loader.Log("photos: a high score's photo is shown between games when the app has one (" + (table ?
            "the game's own high scores are read" : "the phone asks for the initials: the game's high scores could not be read") +
            "); " + w + "x" + h + ", " + buttons.Count + " buttons take one down");
        before = new List<KeyValuePair<string, long>>(now);
        ready = true;
        return true;
    }

    public void Tick() {
        long t = PhotoApp.Ms();
        if (!ready && !Arm(t)) return;
        Scores(t);
        bool press = false;
        foreach (int b in buttons)
            if (Glue.SwitchHeld(b)) { if (down.Add(b)) press = true; } else down.Remove(b);
        if (press) quietAt = t;
        app.Between(PadRuntime.Attract);
        string just;
        var ids = app.Ids(out just);
        if (just != null) { next = just; dueAt = t; }
        bool attract = PadRuntime.Attract && Glue.AttractUp() && !Glue.EntryUp();
        if (attract && !wasAttract) dueAt = t;                          // the first one soon after the game is over
        wasAttract = attract;
        if (showAt >= 0) {
            long gone = t - showAt;
            if (!ids.Contains(have)) { Loader.Log("photos: " + have + " was removed"); Off(); }
            else if (!attract || press || Busy()) Off();
            else if (gone >= ShowMs) Off();
            else fade.alpha = gone < FadeMs ? (float)gone / FadeMs : gone > ShowMs - FadeMs ? (float)(ShowMs - gone) / FadeMs : 1f;
            return;
        }
        if (next != null && !ids.Contains(next)) next = null;
        if (have != null && !ids.Contains(have)) Free();
        string id = next;
        if (id != null && app.Bad(id)) id = next = null;
        for (int k = 0; id == null && k < ids.Count; k++) {
            if (turn >= ids.Count) turn = 0;
            if (app.Bad(ids[turn])) turn++;
            else id = ids[turn];
        }
        if (id == null || !attract) { app.Want(null); return; }
        if (have != id) {
            if (dueAt - t > WaitAhead) { app.Want(null); return; }
            var g = app.Want(id);
            if (g == null || g.Id != id) return;
            Free();
            tex = new Texture2D(2, 2);
            if (!ImageConversion.LoadImage(tex, g.Data)) {
                Free();
                app.SetBad(id);
                Loader.Log("photos: " + id + " could not be fetched - it is no picture");
                return;
            }
            have = id;
        }
        if (t < dueAt || t - quietAt < QuietMs || Busy()) return;
        Show(t, id, ids);
    }
    const int WaitAhead = 6000;

    static bool Busy() {
        return PadVideo.Any() || PadPage.IsOpen || Practice.IsOpen || Types.Up || Coop.Up || PadAttract.Up;
    }

    void Show(long t, string id, List<string> ids) {
        root = new GameObject("PadPhoto");
        UnityEngine.Object.DontDestroyOnLoad(root);
        var c = root.AddComponent<Canvas>();
        c.renderMode = RenderMode.ScreenSpaceOverlay;
        c.sortingOrder = 29999;                                         // over the game's attract, under the app's own pages
        fade = root.AddComponent<CanvasGroup>();
        fade.alpha = 0f;
        Child("black").gameObject.AddComponent<Image>().color = Color.black;
        var img = Child("picture").gameObject.AddComponent<RawImage>();
        img.texture = tex;
        Files.Place(img.rectTransform, new[] { 0, 0, 100, 100 }, tex.width, tex.height);
        showAt = t;
        dueAt = t + EveryMs;
        int at = ids.IndexOf(id);
        turn = (at + 1) % ids.Count;
        next = null;
        if (shows++ < 20) Loader.Log("photos: " + id + " is shown (" + (at + 1) + " of " + ids.Count + ")");
    }

    RectTransform Child(string n) {
        var g = new GameObject(n);
        g.transform.SetParent(root.transform, false);
        var rt = g.AddComponent<RectTransform>();
        rt.anchorMin = Vector2.zero; rt.anchorMax = Vector2.one;
        rt.offsetMin = rt.offsetMax = Vector2.zero;
        return rt;
    }

    void Off() {
        showAt = -1;
        if (root != null) { root.SetActive(false); UnityEngine.Object.Destroy(root); }
        root = null; fade = null;
    }

    void Free() {
        if (tex != null) UnityEngine.Object.Destroy(tex);
        tex = null; have = null;
    }

    // The game's table before a game and after it.  A practice game's scores are nobody's
    void Scores(long t) {
        bool play = !PadRuntime.Attract;
        if (play && !inGame) {
            Read(now);
            before = new List<KeyValuePair<string, long>>(now);
            told.Clear(); typed.Clear(); finals.Clear();
            practice = watch = false;
        }
        if (!play && inGame) { watch = !practice; endAt = t; number = Feed.On.Games; }
        inGame = play;
        if (play && Practice.Game != null) practice = true;
        if (watch && t - endAt > PhotoApp.HoldMs) watch = false;
        if (!play && !watch) return;
        bool entry = watch && Glue.EntryUp();
        if (entry) {
            string s = new string((Glue.Typed() ?? "").Where(char.IsLetterOrDigit).ToArray());
            if (s.Length > 0 && s.Length < 8 && typed.Count < 256) typed.Add(s);
        }
        if (t - readAt < 500) return;
        readAt = t;
        var f = Glue.FinalScores();
        if (f.Count > 0) finals = f;
        if (!watch || entry || !Read(now)) return;
        foreach (var r in PhotoApp.Fresh(before, now, finals, Glue.HouseNames, typed, told)) {
            told.Add(r.Key);
            app.Say(number, r.Key, r.Value.Key, r.Value.Value);
        }
    }
}
}
