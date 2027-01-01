// BlocksStandIn.cs - PadBlocks.cs on a stand-in game, for the tests (PAD-2039): no Unity, no game, a clock of
// its own. Built with mcs beside PadBlocks.cs and run on mono:
//
//   mono standin.exe <mode folder> <the game's mode the played block waits for> <switch> ...
//
// plays proof_spkblocks.py's story (a game, a ball, the game's mode starting, then the switches: a name is a hit,
// "drain" a ball draining, "wait:N" N seconds) with the runtime's moments as PadModes.cs calls them, and prints
// the mode log, then what was left: "END lamps <n> running <n> score <n>".
using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using PadModes;

class SMode : IBMode {
    public string Name, File, Title, Title0;
    public int Seconds;
    public long Points, Made, Total;
    public double EndsAt;
    public bool Running;
    public List<string> Shots = new List<string>();
    public BProgram Blk;
    public static double Now;
    public string BName { get { return Name; } }
    public string BFile { get { return File; } }
    public bool BRunning { get { return Running; } }
    public int BSeconds { get { return Seconds; } }
    public double BLeft { get { return EndsAt > 0 ? Math.Max(0.0, EndsAt - Now) : 0.0; } }
    public void BSetLeft(double secs) { EndsAt = Now + Math.Max(0.0, secs); }
    public long BMade { get { return Made; } }
    public long BTotal { get { return Total; } set { Total = value; } }
    public string BTitle { get { return Title; } set { Title = value; } }
    public BProgram Blocks { get { return Blk; } }
}

class StandIn : IBlocksHost {
    public List<SMode> Modes = new List<SMode>();
    public BPlayer P;
    public bool BallLive;
    public int InPlay = 1;
    public long Score;
    public HashSet<string> GameModesOn = new HashSet<string>();
    public Dictionary<string, int> Lamps = new Dictionary<string, int>();
    readonly List<KeyValuePair<string, double>> held = new List<KeyValuePair<string, double>>();

    public double Now() { return BWatch.Clock(SMode.Now); }
    public string Take(IBMode m, BProgram b) { if (b != null) ((SMode)m).Blk = b; return ""; }
    public void Log(string s) { Console.WriteLine(s); }
    public bool Playing() { return BallLive; }
    public bool HasLamp(string name) { return !name.StartsWith("no "); }
    public bool InGame() { return BallLive; }
    public bool CanStart(IBMode m) { return BallLive; }
    public void Start(IBMode m, string why) { Log(m.BName + ": started by " + why); StartMode((SMode)m); }
    public void Stop(IBMode m, string why) { StopMode((SMode)m, why); }
    public long Award(long points) { Score += points; return points; }
    public int Balls() { return InPlay; }
    public int Player() { return 1; }
    public void Multiball(IBMode m, int balls, int save) {
        int have = Math.Max(1, InPlay);
        if (balls > have) InPlay = balls;
        Log(m.BName + ": multiball, " + balls + " balls asked for (" + have + " in play), ball save " + save + " s");
    }
    // PAD-2743: the game's own ball save, seconds left; "lose" drains a ball it may save
    public double Saver;
    public double BallSaveLeft() { return Saver; }
    public void BallSaveSet(double secs) { Saver = secs; Log("GAME SAVER " + secs.ToString("0.0", CultureInfo.InvariantCulture)); }
    public void BallSaveHand() { Log("the ball is the player's to launch"); }
    public void BallSave(IBMode m, int secs) { Log(m.BName + ": ball save " + secs + " s"); }
    public void GameSound(IBMode m, string name) { Log(m.BName + ": blocks " + name + " played"); }
    public void FileSound(IBMode m, string name) { Log(m.BName + ": blocks " + name + " (a file of the mode's own) playing"); }
    public void Music(IBMode m, string name) { Log(m.BName + ": music " + (name ?? "(its own)")); }
    // PAD-2691: "on:<switch>" / "off:<switch>" steps, and what a coil does: "wire:<coil>:<switch>:<0|1>"
    public Dictionary<string, int> Made = new Dictionary<string, int>();
    public List<string[]> Wires = new List<string[]>();
    public int SwitchOn(string name) { int v; return Made.TryGetValue(name, out v) ? v : -1; }
    public void Coil(IBMode m, string name, int ms) {
        foreach (var x in Wires.Where(x => x[1] == name)) Made[x[2]] = int.Parse(x[3]);
        if (ms > 0) { held.Add(new KeyValuePair<string, double>(name, SMode.Now + ms / 1000.0)); Log(m.BName + ": coil " + name + " held " + ms + " ms"); }
        else Log(m.BName + ": coil " + name + " pulsed");
    }
    public void Paint(string lamp, int rgb) { if (rgb < 0) Lamps.Remove(lamp); else Lamps[lamp] = rgb; }
    public ICollection<string> GameModes() { return GameModesOn; }
    public void Redraw() { }
    public long Setting(IBMode m, string key) { return 0; }     // PAD-2367
    public void Hold(IBMode m, bool on) { Log(m.BName + ": the ball is " + (on ? "held" : "let go")); }
    public void Heard(IBMode m, bool on) { Log(m.BName + ": the game's sounds " + (on ? "on" : "off")); }
    public void Duck(IBMode m, int keep) { Log(m.BName + ": music dips to " + keep + "%"); }
    public long AllPlayed(IBMode m) { return 0; }
    // PAD-2369
    public bool Video;
    readonly List<KeyValuePair<Action, double>> later = new List<KeyValuePair<Action, double>>();
    public void OnlineAdd(IBMode m, string count, long n) { Log(m.BName + ": online " + count + " +" + n); }
    public void Flippers() { Log("FLIPPERS " + (P.FlippersOff() ? "off" : "on")); }
    public bool VideoPlaying() { return Video; }
    public void MenuHold(IBMode m, bool on) { Log("HOLD " + (on ? "on" : "off")); }
    public void Clip(IBMode m, string file, bool loop) {
        later.Clear();
        if (file != null && !loop) later.Add(new KeyValuePair<Action, double>(P.ClipOver, SMode.Now + 1.0));
    }
    public Action GameShow(IBMode m, string name, Action over) {
        var k = new KeyValuePair<Action, double>(over, SMode.Now + 1.0);
        later.Add(k);
        return () => later.Remove(k);
    }
    public void View() {
        var v = P.MenuView();
        if (v != null) Log("MENU " + v.Title + " | " + string.Join(" | ", v.Rows.Select(r => (r.Value ? "*" : "") + r.Key).ToArray()) + " | " + v.Secs + " s");
        if (P.Gauge != null) Log("GAUGE " + P.Gauge.Lit + " of " + P.Gauge.Pips + " " + P.Gauge.Rgb.ToString("x6"));
    }

    public void StartMode(SMode m) {
        if (m.Running) return;
        m.Running = true; m.Made = 0; m.Total = 0;
        m.EndsAt = m.Seconds > 0 ? SMode.Now + m.Seconds : 0;
        m.Title = m.Title0;
        Log(m.Name + ": STARTED (" + (m.Seconds > 0 ? m.Seconds + " s" : "until the ball ends") + ")");
        if (m.Blk != null) P.Started(m);
    }

    public void StopMode(SMode m, string why) {
        if (!m.Running) return;
        m.Running = false;
        Log(m.Name + ": ended (" + why + "), " + m.Made + " shot(s), total " + m.Total);
        if (m.Blk != null) P.Ended(m, why);
    }

    public void Switch(string name) {
        if (!BallLive) return;
        if (P.MenuTakes(name)) { Log("BUTTON " + name + (P.MenuDown(name) ? " hidden" : " seen")); View(); return; }     // PAD-2369
        var ran = new HashSet<IBMode>(Modes.Where(x => x.Running).Cast<IBMode>());
        foreach (var m in Modes) {
            if (m.Running && P.CodeShot(m, name)) continue;      // PAD-2495
            if (m.Running && m.Shots.Contains(name)) {
                m.Made++;
                m.Total += Award(m.Points);
                Log(m.Name + ": shot " + m.Made + " on " + name);
                if (m.Blk != null) P.AnyShot(m, name);
            }
        }
        P.Switch(name, ran);
    }

    public void Frame() {
        foreach (var m in Modes) if (m.Running && m.EndsAt > 0 && SMode.Now >= m.EndsAt) StopMode(m, "time ran out");
        foreach (var h in held.Where(x => x.Value <= SMode.Now).ToList()) { held.Remove(h); Log("let go of " + h.Key); }
        foreach (var k in later.Where(x => x.Value <= SMode.Now).ToList()) { later.Remove(k); k.Key(); }     // PAD-2369
        P.Tick();
    }

    public void Wait(double secs) {
        double end = SMode.Now + secs;
        while (SMode.Now < end) { SMode.Now += 0.05; Saver = Math.Max(0.0, Saver - 0.05); Frame(); }
    }

    public void BallEnd() {
        P.BallEnd();
        BallLive = false;
        foreach (var m in Modes) StopMode(m, "the ball ended");
    }
}

static class Program {
    static int Main(string[] args) {
        if (args.Length < 2) { Console.Error.WriteLine("usage: standin.exe <mode folder> <game mode> <switch> ..."); return 2; }
        SMode.Now = 1000.0;
        var g = new StandIn();
        foreach (var f in Directory.GetFiles(args[0], "*.mode").OrderBy(x => x, StringComparer.Ordinal)) {
            var k = new Dictionary<string, string>();
            foreach (var ln in File.ReadAllLines(f)) {
                int i = ln.IndexOf('=');
                if (i > 0) k[ln.Substring(0, i).Trim()] = ln.Substring(i + 1).Trim();
            }
            string v;
            var m = new SMode { File = Path.GetFileName(f) };
            m.Name = k.TryGetValue("name", out v) ? v : m.File;
            m.Title = m.Title0 = k.TryGetValue("title", out v) ? v : m.Name;
            m.Seconds = k.TryGetValue("seconds", out v) ? int.Parse(v, CultureInfo.InvariantCulture) : 20;
            m.Points = k.TryGetValue("points", out v) ? long.Parse(v, CultureInfo.InvariantCulture) : 1000000;
            if (k.TryGetValue("shots", out v)) m.Shots = v.Split(new[] { ' ' }, StringSplitOptions.RemoveEmptyEntries).ToList();
            string blk = f.Substring(0, f.Length - 5) + ".blk";
            if (File.Exists(blk)) m.Blk = new BProgram(File.ReadAllText(blk), m.Name);
            if (k.TryGetValue("code", out v)) {                  // PAD-2495
                try {
                    var run = new CodeRun(Path.Combine(args[0], v + ".dll"), m.Name, g.Log);
                    m.Blk = run.Program();
                    g.Log(m.File + ": code " + run.File + ": " + string.Join(" ", run.Has.ToArray()));
                } catch (Exception e) { g.Log(m.File + ": FAIL - its code " + v + ".cs cannot be read: " + e.Message); }
            }
            g.Modes.Add(m);
        }
        g.P = new BPlayer(g, g.Modes.Cast<IBMode>());
        g.P.GameStart();
        g.BallLive = true;
        g.P.BallStart();
        g.Wait(0.5);
        g.GameModesOn.Add(args[1]);            // the game's own mode starts once the ball is in play
        g.Wait(0.5);
        foreach (var w in args.Skip(2)) {
            if (w.StartsWith("wait:")) { g.Wait(double.Parse(w.Substring(5), CultureInfo.InvariantCulture)); continue; }
            if (w.StartsWith("on:") || w.StartsWith("off:")) { g.Made[w.Split(':')[1]] = w.StartsWith("on:") ? 1 : 0; continue; }     // PAD-2691
            if (w.StartsWith("swap:")) {                             // PAD-2746: the file's changed rules, as blkwatch_core.py puts them there
                string live = Path.Combine(Environment.GetEnvironmentVariable("PAD_BLK_DIR"), "live_w-1");
                File.Copy(w.Substring(5), live + ".swap", true);
                System.Threading.Thread.Sleep(450);
                g.Wait(0.1);
                g.Log("SWAP " + (File.Exists(live + ".done") ? File.ReadAllText(live + ".done").Trim() : "-")
                      + " lamps " + string.Join(",", g.Lamps.Keys.ToArray()));
                continue;
            }
            if (w.StartsWith("wire:")) { g.Wires.Add(w.Split(':')); continue; }
            if (w == "tilt") { g.BallLive = false; g.Wait(0.2); continue; }
            if (w == "view") { g.View(); continue; }                 // PAD-2369
            if (w.StartsWith("video:")) {                            // PAD-2369: video:on, or video:<won 0|1>:<score>:<paid>
                var q = w.Split(':');
                g.Video = q[1] == "on";
                if (!g.Video) foreach (var m in g.Modes.Where(x => x.Running && x.Blk != null).ToList()) {
                    g.P.VideoDone(m, q[1] == "1", long.Parse(q[2]), long.Parse(q[3]));
                    g.StopMode(m, q[1] == "1" ? "won" : "lost");
                }
                g.Wait(0.2);
                continue;
            }
            if (w.StartsWith("saver:")) { g.Saver = double.Parse(w.Substring(6), CultureInfo.InvariantCulture); continue; }      // PAD-2743
            if (w == "save?") { g.Log("SAVER " + g.Saver.ToString("0.0", CultureInfo.InvariantCulture) + " lamps " + string.Join(",", g.Lamps.Keys.ToArray())); continue; }
            if (w == "lose") {
                if (g.Saver > 0) { g.Log("GAME saved the ball"); g.P.BallSaved(); }
                else { g.Log("GAME lost the ball"); g.BallEnd(); }
                continue;
            }
            if (w == "drain") {
                g.InPlay--;
                if (g.InPlay <= 0) { g.Wait(0.2); g.BallEnd(); }
            } else g.Switch(w);
            g.Wait(2.5);
        }
        Console.WriteLine("END lamps " + g.Lamps.Count + " running " + g.Modes.Count(x => x.Running) + " score " + g.Score);
        return 0;
    }
}
