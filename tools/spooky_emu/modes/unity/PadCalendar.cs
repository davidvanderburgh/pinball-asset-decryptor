// PadCalendar.cs - PAD-2577: a theme with dates is worn on those days, every year, and the usual look comes back after.
// The same as tools/jjp_emu/padcalendar.h, which says how it goes (core/theme_dates.py is the reference).  Nothing of
// Unity's in here: the tests run it by itself.
using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;

public static class PadCalendar {
    public class Run { public int Theme; public int From, To; }
    public static readonly List<Run> Dates = new List<Run>();       // themes.cfg's dates lines, the one worn first first
    public static int Year, Today, On, Kept = 1, Music, Auto, MusicKept = 1;
    public static SortedDictionary<int, int> Skip = new SortedDictionary<int, int>(), MusicSkip = new SortedDictionary<int, int>();

    static int InYear(int md, int y) { return md == 229 && !DateTime.IsLeapYear(y) ? 228 : md; }

    // the day (yyyymmdd) the run of the dates a..b that today falls in began, 0 outside them
    public static int Began(int today, int a, int b) {
        if (today == 0) return 0;
        int y = today / 10000, md = today % 10000, f = InYear(a, y), t = InYear(b, y), at;
        if (f <= t) at = md >= f && md <= t ? y : 0;
        else at = md >= f ? y : md <= t ? y - 1 : 0;
        return at > 0 ? at * 10000 + InYear(a, at) : 0;
    }

    static int RunOf(Run r) { return Began(Today, r.From, r.To); }

    static SortedDictionary<int, int> Skips(string s) {
        var got = new SortedDictionary<int, int>();
        foreach (var one in (s ?? "").Split(',')) {
            var p = one.Split(':');
            int t, day;
            if (p.Length == 2 && int.TryParse(p[0], out t) && int.TryParse(p[1], out day) &&
                (Today == 0 || Dates.Any(r => r.Theme == t && RunOf(r) == day))) got[t] = day;      // dates that are over are let go
        }
        return got;
    }

    static void Over(SortedDictionary<int, int> skip) { foreach (var r in Dates) if (RunOf(r) != 0) skip[r.Theme] = RunOf(r); }

    static string Text(SortedDictionary<int, int> skip) {
        return string.Join(",", skip.Select(kv => kv.Key.ToString(CultureInfo.InvariantCulture) + ":" +
                                                  kv.Value.ToString(CultureInfo.InvariantCulture)).ToArray());
    }

    // The theme this start wears: the operator's saved one, or the one whose dates hold the day.
    public static int Start(DateTime now, int saved, string skip, string musicSkip) {
        Year = now.Year; Kept = saved; On = 0;
        Today = Year >= 2024 ? Year * 10000 + now.Month * 100 + now.Day : 0;       // an earlier year is a clock nobody set
        Skip = Skips(skip); MusicSkip = Skips(musicSkip);
        foreach (var r in Dates) {
            int day = RunOf(r), was;
            if (day == 0 || (Skip.TryGetValue(r.Theme, out was) && was == day)) continue;
            return On = r.Theme;
        }
        return saved;
    }

    // ... and the music mode, music[theme] of modes, or the operator's saved one.
    public static int StartMusic(int saved, IDictionary<int, int> music, int modes) {
        int m;
        MusicKept = saved;
        if (On == 0 || MusicSkip.ContainsKey(On) || !music.TryGetValue(On, out m) || m < 1 || m > modes) return saved;
        return Music = Auto = m;
    }

    // The row moved to theme at: the music mode that goes with it.
    public static int MusicFor(int at, int mode, IDictionary<int, int> music, int modes) {
        int m;
        if (music.TryGetValue(at, out m) && m >= 1 && m <= modes) return Auto = m;
        return On != 0 && mode == Auto ? MusicKept : mode;                       // the dated theme's music goes with it
    }

    // What the settings file says for the Theme row at a theme: the operator's pick, never the one worn for its dates.
    public static int Keep(int at, out string skips) {
        var s = new SortedDictionary<int, int>(Skip);
        if (On != 0) { if (at == On) at = Kept; else Over(s); }
        skips = Text(s);
        return at;
    }

    public static int KeepMusic(int at, int mode, out string skips) {
        var s = new SortedDictionary<int, int>(MusicSkip);
        if (On != 0 && Music != 0 && at == On) { if (mode == Music) mode = MusicKept; else Over(s); }
        skips = Text(s);
        return mode;
    }

    public static string Said() {
        if (Dates.Count == 0) return "";
        if (Today == 0) return "themes by date: the machine's clock says " + Year + ", so it was never set: no theme is put on by date";
        return "themes by date: today is " + Today + ": " + (On != 0 ? "theme " + On + " is worn (the operator's pick, theme " + Kept +
            ", is kept)" : Dates.Any(r => RunOf(r) != 0) ? "the operator has picked since the dates began" : "no theme is put on by date");
    }
}
