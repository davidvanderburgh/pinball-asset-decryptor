// PadCards.cs - PAD-2496: the awards at the end of a co-op or teams game, and the characters its players pick, on Spooky's
// Unity games: the rules alone, with no Unity in them (tests/test_pad2496_unity.py runs them on Mono).  title.cfg: awards,
// characters, character1 .. character8, and character_buttons (left, right, pick), which the build writes from the port.
// tools/jjp_emu/mkjjpmodes.py says what each line means; PadModes.cs has the game's side (PadRuntime.PickCharacter, OwnSave).
using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;

namespace PadModes {

public static class Cards {
    public sealed class Award { public string Key, Words; }
    public sealed class Char { public string Name, Ability, Line; }
    public sealed class Card { public string Title, Who, Foot; }

    static readonly string[] keys = { "points", "mode_points", "modes_won", "modes_started", "longest_ball" };
    static readonly string[] words = { "MOST POINTS", "MOST CUSTOM MODE POINTS", "MOST MODES WON", "MOST MODES STARTED", "LONGEST BALL (SEC)" };
    static readonly string[] usual = { "points", "modes_won", "modes_started", "longest_ball" };
    static readonly string[] abilities = { "none", "more_time", "fewer_shots", "double_points", "mode_save", "ball_save" };
    public const float Seconds = 3.5f;           // an award's time on the screen
    public const int PickSeconds = 20, More = 125, Fewer = 75, Times = 2, Save = 10, Most = 8;

    public static List<Award> Awards = new List<Award>();
    public static List<Char> Chars = new List<Char>();
    public static readonly List<Card> Queue = new List<Card>();
    static readonly int[] pick = { -1, -1, -1, -1 };
    static readonly Dictionary<string, long[]> counts = new Dictionary<string, long[]>();

    static string Tidy(string s) { return string.Join(" ", (s ?? "").Split((char[])null, StringSplitOptions.RemoveEmptyEntries)); }

    // awards = on | off | key[: words], ...; null when it cannot be read
    public static List<Award> ParseAwards(string v) {
        string w = Tidy(v), l = w.ToLowerInvariant();
        var o = new List<Award>();
        if (l == "" || l == "off" || l == "no") return o;
        if (l == "on" || l == "yes") return usual.Select(k => new Award { Key = k, Words = words[Array.IndexOf(keys, k)] }).ToList();
        foreach (var part in w.Split(',')) {
            int at = part.IndexOf(':');
            string k = (at < 0 ? part : part.Substring(0, at)).Trim().ToLowerInvariant();
            string say = at < 0 ? "" : part.Substring(at + 1).Trim().ToUpperInvariant();
            int n = Array.IndexOf(keys, k);
            if (n < 0) return null;
            o.Add(new Award { Key = k, Words = say == "" ? words[n] : say.Length > 27 ? say.Substring(0, 27) : say });
        }
        return o;
    }

    // name | ability | line; null for none
    public static Char ParseChar(string v) {
        var got = (v ?? "").Split('|').Select(Tidy).Concat(new[] { "", "" }).ToArray();
        string ability = got[1].ToLowerInvariant();
        if (ability == "") ability = "none";
        if (got[0] == "" || Array.IndexOf(abilities, ability) < 0) return null;
        return new Char { Name = got[0].ToUpperInvariant(), Ability = ability, Line = got[2] };
    }

    // what title.cfg asks for (get: key -> its words, "" when it has none); both need its Co-op Play row
    public static void Load(Func<string, string> get, bool coop, Action<string> log) {
        var aw = ParseAwards(get("awards"));
        if (aw == null) { log("title.cfg awards = " + get("awards") + ": not a list of awards; none"); aw = new List<Award>(); }
        var ch = new List<Char>();
        string w = get("characters").Trim().ToLowerInvariant();
        if (w == "on" || w == "yes") {
            for (int n = 1; n <= Most; n++) { var c = ParseChar(get("character" + n)); if (c != null) ch.Add(c); }
            if (ch.Count == 0)
                foreach (var s in new[] { "THE CLOCK | more_time | Modes last longer", "THE ACE | fewer_shots | Modes need fewer shots",
                                          "THE STAR | double_points | Modes score double", "THE GUARD | ball_save | Longer ball save" })
                    ch.Add(ParseChar(s));
        }
        if (aw.Count + ch.Count > 0)
            log("co-op: " + aw.Count + " award(s), " + ch.Count + " character(s)" + (coop ? "" : " - the co-op row is off, so none show"));
        Awards = coop ? aw : new List<Award>();
        Chars = coop ? ch : new List<Char>();
        NewGame();
    }

    // nobody has picked, nothing is counted, no award waits to show
    public static void NewGame() {
        for (int i = 0; i < 4; i++) pick[i] = -1;
        Queue.Clear();
        foreach (var k in keys) counts[k] = new long[4];
    }

    // n more of an award's count for player index p (the longest ball: the longest)
    public static void Count(string key, int p, long n) {
        long[] c;
        if (p < 0 || p > 3 || !counts.TryGetValue(key, out c)) return;
        c[p] = key == "longest_ball" ? Math.Max(c[p], n) : c[p] + n;
    }

    // who has the most, and how much: PLAYER 2, PLAYERS 1+3, ALL PLAYERS; null when nobody has any
    public static string Won(long[] of, out long best, out int one) {
        best = of.Length > 0 ? of.Max() : 0; one = -1;
        if (best <= 0) return null;
        long top = best;
        var who = Enumerable.Range(0, of.Length).Where(i => of[i] == top).ToArray();
        if (who.Length == 1) one = who[0];
        return who.Length == of.Length ? "ALL PLAYERS" : who.Length == 1 ? "PLAYER " + (who[0] + 1)
             : "PLAYERS " + string.Join("+", who.Select(i => (i + 1).ToString()).ToArray());
    }

    // the game is over: a card an award, shown after the result
    public static void GameOver(long[] scores, int players, Action<string> log) {
        Queue.Clear();
        int n = Math.Min(4, players);
        if (n < 2) return;
        foreach (var a in Awards) {
            long best; int one;
            string who = Won((a.Key == "points" ? scores : counts[a.Key]).Take(n).ToArray(), out best, out one);
            if (who == null) { log("co-op: award " + a.Words + ": nobody has any"); continue; }
            var c = Of(one);
            string many = best.ToString("N0", CultureInfo.InvariantCulture);
            log("co-op: award " + a.Words + ": " + who + " with " + best + (c != null ? " as " + c.Name : ""));
            Queue.Add(new Card { Title = a.Words, Who = who, Foot = many + (c != null ? "  " + c.Name : "") });
        }
    }

    // player index p's character, or null
    public static Char Of(int p) { return p >= 0 && p < 4 && pick[p] >= 0 && pick[p] < Chars.Count ? Chars[pick[p]] : null; }
    public static string Ability(int p) { var c = Of(p); return c == null ? "none" : c.Ability; }
    public static void Take(int p, int at) { if (p >= 0 && p < 4) pick[p] = at; }

    // the characters nobody has yet; all of them once each is taken
    public static List<int> Choices() {
        var free = Enumerable.Range(0, Chars.Count).Where(i => Array.IndexOf(pick, i) < 0).ToList();
        return free.Count > 0 ? free : Enumerable.Range(0, Chars.Count).ToList();
    }

    // the list's heading while a character is lit
    public static string Head(int p, int at) { string l = Chars[at].Line; return "PLAYER " + (p + 1) + ": " + (l == "" ? "CHOOSE" : l.ToUpperInvariant()); }

    // a mode's seconds, or its shots with count, with an ability: rounded, at least 1, 0 stays 0
    public static int Scale(int n, string ability, bool count) {
        int pct = count ? (ability == "fewer_shots" ? Fewer : 100) : ability == "more_time" ? More : 100;
        return n <= 0 || pct == 100 ? n : Math.Max(1, (n * pct + 50) / 100);
    }
}

}
