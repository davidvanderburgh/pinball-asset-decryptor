// PadQuiet.cs - PAD-2488: quiet hours on Spooky's Unity games.  title.cfg `quiet_hours = on | <start> <end>
// [<volume>]` puts a Quiet Hours row (Off, On; Off by default) on the settings page (tools/jjp_emu/mkjjpmodes.py
// QUIET_ROW, parse_quiet).  On, between the two times by the machine's own clock, the game plays no louder than
// <volume> (0 to the top of its own master volume; half of what it is set to when there is none) and its knocker and
// shaker are not fired.  The game's own setting is never changed: the cap is AudioListener.volume, which none of
// these games uses, and it goes on over whatever the game sets its channels to.  Clips the games play straight to
// the sound card (VideoAudioOutputMode.Direct) do not pass the listener: their own level is turned down with it.
//
// The coils: every message to the board goes through one method of the game's (Glue.QuietSend).  It is detoured
// only while it is quiet, and a message that would fire one of the two coils is dropped there: the game's, and ours.
using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using System.Reflection;
using System.Text;
using UnityEngine;
using UnityEngine.Video;

namespace PadModes {

public static class PadQuiet {
    public const string Row = "Quiet Hours", Help = "Lower volume at night, no knocker or shaker. Off by default.";
    const float Check = 3f, Clips = 1f;            // seconds between looks at the clock and the volume, and at the clips
    const int Year = 2024;                         // an earlier year is a clock nobody set: never quiet
    static readonly string[] Names = { "Off", "On" }, CoilNames = { "knocker", "shaker" };

    public static bool On;                         // title.cfg has it: the row is on the page
    static int at, start, end, night = -1;         // the row; minutes after midnight; -1 = half of the machine's own
    static bool quiet, failed;
    static int seen = -1;
    static float next, nextClips, gain = 1f, now, capped;
    static Detour send;
    static readonly Dictionary<int, string> held = new Dictionary<int, string>();
    static readonly SortedDictionary<string, int> dropped = new SortedDictionary<string, int>();
    static readonly Dictionary<VideoPlayer, float[]> clips = new Dictionary<VideoPlayer, float[]>();   // its own level, ours

    // title.cfg quiet_hours -> false when off or wrong; volume -1 when there is none
    public static bool Parse(string v, out int start, out int end, out int volume) {
        start = 22 * 60; end = 8 * 60; volume = -1;
        var w = (v ?? "").Trim().ToLowerInvariant().Split(new[] { ' ', '\t' }, StringSplitOptions.RemoveEmptyEntries);
        if (w.Length == 1 && (w[0] == "on" || w[0] == "yes")) return true;
        if (w.Length != 2 && w.Length != 3) return false;
        return Clock(w[0], out start) && Clock(w[1], out end) &&
            (w.Length == 2 || int.TryParse(w[2], NumberStyles.None, CultureInfo.InvariantCulture, out volume));
    }
    static bool Clock(string s, out int min) {
        min = 0;
        int h, m;
        var p = s.Split(':');
        if (p.Length != 2 || !int.TryParse(p[0], NumberStyles.None, CultureInfo.InvariantCulture, out h) ||
            !int.TryParse(p[1], NumberStyles.None, CultureInfo.InvariantCulture, out m) || h > 23 || m > 59) return false;
        min = h * 60 + m;
        return true;
    }
    // minute t is from start up to end (they may pass midnight; the same = never)
    public static bool Inside(int t, int start, int end) { return start <= end ? t >= start && t < end : t >= start || t < end; }

    public static void Load(Dictionary<string, string> title) {
        string v = PadRuntime.Get(title, "quiet_hours", "off").Trim();
        On = Parse(v, out start, out end, out night);
        at = 0;
        if (!On && v != "" && v.ToLowerInvariant() != "off" && v.ToLowerInvariant() != "no")
            Loader.Log("title.cfg quiet_hours = " + v + ": want on, off, or 22:00 08:00 2; no quiet hours");
    }
    public static void Saved(Dictionary<string, string> got) {
        string s;
        if (On && got.TryGetValue("quiet_hours", out s)) at = s.Trim() == "on" ? 1 : 0;
    }
    public static void SaveLines(StringBuilder sb) { if (On) sb.Append("quiet_hours = " + (at != 0 ? "on" : "off") + "\n"); }
    public static string Now() { return On ? ", quiet hours " + Names[at] : ""; }
    public static void AddRows(List<PadLevels.Row> rows) {
        if (On) rows.Add(new PadLevels.Row { Label = Row, Values = (string[])Names.Clone(), At = at, Put = i => at = i, Help = Help });
    }

    static string Hm(int t) { return (t / 60).ToString("00") + ":" + (t % 60).ToString("00"); }
    static string G(float v) { return v.ToString("0.##", CultureInfo.InvariantCulture); }

    // every frame, in attract too
    public static void Tick() {
        if (!On) return;
        float t = Time.realtimeSinceStartup;
        if (seen < 0) Loader.Log("quiet hours: the row is " + Names[at] + ", " + Hm(start) + " to " + Hm(end) + ", volume " + (night < 0 ? "half" : "" + night));
        if (quiet && t >= nextClips) { nextClips = t + Clips; DirectClips(gain); }
        if (t < next && at == seen) return;
        next = t + Check; seen = at;
        try { Look(); }
        catch (Exception e) { if (!failed) { failed = true; Loader.Log("quiet hours: FAIL: " + e); } }
    }

    static void Look() {
        var c = DateTime.Now;
        int min = c.Hour * 60 + c.Minute;
        bool want = at != 0 && c.Year >= Year && Inside(min, start, end);
        if (!want && !quiet) return;
        float v = Glue.QuietVolume();
        if (v < 0f) return;                                    // the game's settings are not up yet
        if (!want) {
            quiet = false;
            Gain(1f);
            if (send != null) { send.Out(); send = null; }
            Loader.Log("quiet hours: off (" + Hm(min) + ", volume " + G(v) + ", not fired: " +
                (dropped.Count == 0 ? "nothing" : string.Join(" ", dropped.Select(x => x.Key + " " + x.Value).ToArray())) + ")");
            return;
        }
        float cap = Math.Min(v, night < 0 ? v / 2f : night);
        if (!quiet) {
            dropped.Clear(); held.Clear();
            foreach (var n in CoilNames) {
                int k = Glue.CoilNumber(n);
                if (k < 0) continue;
                held[k] = n;
                Glue.CoilRelease(n);
            }
            if (held.Count > 0) Hook();
            Loader.Log("quiet hours: on (" + Hm(min) + ", volume " + G(v) + " -> " + G(cap) + ", " + (held.Count == 0 ? "no knocker or shaker" :
                send == null ? "knocker and shaker NOT held" : string.Join(" and ", held.Values.ToArray()) + " off") + ")");
        } else if (v != now) Loader.Log("quiet hours: volume " + G(v) + " -> " + G(cap));
        quiet = true;
        now = v; capped = cap;
        Gain(v <= cap ? 1f : Mathf.Clamp01(Glue.QuietCurve(cap) / Math.Max(1e-6f, Glue.QuietCurve(v))));
    }

    static void Gain(float g) {
        gain = g;
        AudioListener.volume = g;
        DirectClips(g);
    }

    // clips that go straight to the sound card: turned down by the same amount, and back up after
    static void DirectClips(float g) {
        foreach (var p in UnityEngine.Object.FindObjectsOfType<VideoPlayer>()) {
            if (p.audioOutputMode != VideoAudioOutputMode.Direct || !p.canSetDirectAudioVolume) continue;
            float is_ = p.GetDirectAudioVolume(0);
            float[] was;
            if (!clips.TryGetValue(p, out was) || Mathf.Abs(is_ - was[1]) > 0.001f) {
                if (g >= 1f) continue;
                clips[p] = was = new[] { is_, is_ };           // new here, or the game set it again
            }
            was[1] = was[0] * g;
            for (ushort i = 0; i < Math.Max((ushort)1, p.audioTrackCount); i++) p.SetDirectAudioVolume(i, was[1]);
        }
        if (g >= 1f) clips.Clear();
    }

    static void Hook() {
        var ours = typeof(PadQuiet).GetMethod("Send", BindingFlags.Static | BindingFlags.NonPublic);
        try { send = new Detour(Glue.QuietSend(), ours); }
        catch (Exception e) { send = null; Loader.Log("quiet hours: the knocker and shaker cannot be held: " + e.Message); }
    }

    // in place of the game's own send, while it is quiet
    static void Send(byte[] cmd) {
        int c = cmd == null ? -1 : Glue.QuietFires(cmd);
        string n;
        if (c >= 0 && held.TryGetValue(c, out n)) {
            int k;
            dropped.TryGetValue(n, out k);
            dropped[n] = k + 1;
            if (k == 0) Loader.Log("quiet hours: " + n + " not fired");
            return;
        }
        var d = send;
        if (d == null) Glue.QuietPass(cmd); else d.Call(() => Glue.QuietPass(cmd));
    }

    // Spooky's Warden board: 3E, what to do, the coil, ...  -> the coil it fires, or -1 (an off, a setting, a light)
    public static int WardenFires(byte[] c) {
        if (c.Length < 3 || c[0] != 62) return -1;
        switch (c[1]) {
            case 131: return c.Length > 3 && c[3] > 0 ? c[2] : -1;                       // set_pwm; 0 is off
            case 132: case 133: case 149: case 166: case 186: case 187: case 191: return c[2];
        }
        return -1;
    }
}

}
