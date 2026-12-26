// PadTypes.cs - game types and their score tables (PAD-2367; tools/jjp_emu/MODES.md has the keys):
//   game_type     a line of the flipper menu (Practice, PadModes.cs): the mode starts on each player's first ball
//   game_over     yes: the mode is the whole game: one ball a player, the flippers go off when the mode is over
//   score_table   the best totals of the mode with three initials each, shown in attract; a player who makes a place
//                 types the initials with the flippers once the game is back in attract.  On a mode with no game_type
//                 it keeps the best runs of every game but a practice game (PAD-2491)
// The places are in pad_scores_<mode>.txt beside the settings page's file.
using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Text;
using UnityEngine;
using UnityEngine.UI;

namespace PadModes {

public class ScoreTable {
    public CMode M;
    public int Places;
    public List<KeyValuePair<long, string>> Rows = new List<KeyValuePair<long, string>>();
    public float Every, Secs, Next;
    public int Lit = -1;                                        // a new place, to be shown once
    public string Path;

    // a total into the rows; the older of two equal ones stays above -> its place from 0, or -1
    public static int Put(List<KeyValuePair<long, string>> rows, long total, string who, int places) {
        int i = 0;
        while (i < rows.Count && rows[i].Key >= total) i++;
        if (total <= 0 || i >= places) return -1;
        rows.Insert(i, new KeyValuePair<long, string>(total, who));
        if (rows.Count > places) rows.RemoveRange(places, rows.Count - places);
        return i;
    }

    // "<total> <initials>" a line
    public static List<KeyValuePair<long, string>> Parse(string text, int places) {
        var rows = new List<KeyValuePair<long, string>>();
        foreach (var raw in text.Split('\n')) {
            string s = raw.Trim();
            int sp = s.IndexOf(' ');
            long n;
            if (!long.TryParse(sp < 0 ? s : s.Substring(0, sp), NumberStyles.None, CultureInfo.InvariantCulture, out n)) continue;
            string who = sp < 0 ? "" : s.Substring(sp + 1).Trim();
            Put(rows, n, who.Length > 3 ? who.Substring(0, 3) : who, places);
        }
        return rows;
    }

    public void Save() {
        try {
            var b = new StringBuilder("# PAD score table of " + M.Name + ": a total and its initials a line, best first\n");
            foreach (var r in Rows) b.Append(r.Key.ToString(CultureInfo.InvariantCulture)).Append(' ').Append(r.Value).Append('\n');
            string tmp = Path + ".tmp";
            File.WriteAllText(tmp, b.ToString());
            if (File.Exists(Path)) File.Replace(tmp, Path, null); else File.Move(tmp, Path);
            Loader.Log("score table: saved to " + Path);
        } catch (Exception e) { Loader.Log("score table: NOT saved (" + e.Message + ")"); }
    }
}

public static class Types {
    public const int Max = 9;
    public const float First = 15f, Idle = 20f, Repeat = 0.6f, Step = 0.12f;
    public const string Letters = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 <";

    class Made { public ScoreTable T; public int Player, Place; public long Total; }

    public static readonly List<CMode> All = new List<CMode>();
    public static CMode Game;                                   // the game type being played
    public static bool Over;                                    // ... and it is the whole game (game_over)
    static readonly List<ScoreTable> tables = new List<ScoreTable>();
    static Dictionary<string, string> title = new Dictionary<string, string>();
    static readonly HashSet<int> had = new HashSet<int>();      // the players whose first ball started it
    static readonly Dictionary<ScoreTable, Dictionary<int, long>> best = new Dictionary<ScoreTable, Dictionary<int, long>>();
    static readonly List<List<Made>> made = new List<List<Made>>();     // a player's places, the initials to come
    static PadRuntime rt;
    static ScoreTable cur;                                      // the table on the screen
    static int lit = -1, at;
    static float until, gap, lDown = -1f, rDown = -1f, last, step;
    static bool both, inside;
    static string typed = "", drawn = "";
    static Panel panel;
    static TablePanel sheet;

    static readonly long born = DateTime.UtcNow.Ticks;          // as PadAttract's: the game's clock can run ahead
    static float Wall() { return (float)((DateTime.UtcNow.Ticks - born) / 1e7); }

    public static bool Any { get { return All.Count > 0; } }
    public static bool Entering { get { return made.Count > 0; } }
    public static bool Up { get { return made.Count > 0 || cur != null || tables.Any(x => x.Lit >= 0); } }
    public static bool Tables { get { return tables.Count > 0; } }

    static string Get(string k, string def) { string v; return title.TryGetValue(k, out v) && v.Trim().Length > 0 ? v.Trim() : def; }
    static string Said(string v) { return v.ToLowerInvariant() == "none" ? "" : v; }

    // after the modes are read
    public static void Load(PadRuntime r, Dictionary<string, string> t, string modeDir) {
        rt = r; title = t;
        All.Clear(); tables.Clear();
        foreach (var m in r.All) {
            if (Typed(m)) {
                if (All.Count >= Max) continue;
                All.Add(m);
            }
            int places = Math.Min(10, Whole(m.Get("score_table", "0"), 0));
            if (places <= 0) continue;
            var x = new ScoreTable { M = m, Places = places, Every = Math.Max(5, Whole(m.Get("score_table_every", "45"), 45)),
                Secs = Math.Max(2, Whole(m.Get("score_table_seconds", "8"), 8)) };
            x.Path = Path.Combine(Path.GetDirectoryName(PadLevels.SettingsPath(modeDir)),
                                  "pad_scores_" + Path.GetFileNameWithoutExtension(m.File) + ".txt");
            try { if (File.Exists(x.Path)) x.Rows = ScoreTable.Parse(File.ReadAllText(x.Path), places); }
            catch (Exception e) { Loader.Log("score table: " + x.Path + ": " + e.Message); }
            tables.Add(x);
        }
        if (Any) Loader.Log("game types: " + All.Count + " on the menu, " + tables.Count + " with a score table");
        else if (Tables) Loader.Log("score tables: " + tables.Count + ", of the modes' best runs in any game");
    }

    static bool Typed(CMode m) { return m.Get("game_type", "").Trim().Length > 0; }

    static int Whole(string s, int def) {
        int n;
        return int.TryParse(s.Trim(), NumberStyles.Integer, CultureInfo.InvariantCulture, out n) ? n : def;
    }

    // ------------------------------------------------------------------ the menu (Practice draws it)
    public static string Normal { get { return Any ? Get("game_type_normal", "NORMAL GAME") : "NORMAL GAME"; } }
    public static string Heading { get { return Get("game_type_title", "GAME TYPE"); } }
    public static string Hint { get { return Said(Get("game_type_hint", "FLIPPERS TO CHOOSE - START TO PLAY")); } }

    public static CMode Look() {
        var m = new CMode { File = "title.cfg", Name = "the game type menu" };
        m.K["panel_color"] = Get("game_type_panel_color", "000000e0");
        m.K["title_color"] = Get("game_type_title_color", "ffdc00");
        m.K["value_color"] = Get("game_type_pick_color", "ffffff");
        m.K["timer_color"] = Get("game_type_hint_color", "c8c8c8");
        m.K["font_title"] = Get("game_type_font_title", "");
        m.K["font_value"] = Get("game_type_font_item", "");
        m.K["font_timer"] = Get("game_type_font_hint", "");
        m.K["panel_at"] = Get("game_type_at", "");
        m.K["title_at"] = Get("game_type_title_at", "");
        m.K["value_at"] = Get("game_type_lines_at", "");
        m.K["timer_at"] = Get("game_type_hint_at", "");
        return m;
    }

    // the picture under the menu, while it is up
    public static void Under(bool on) {
        string pic = Get("game_type_picture", "");
        if (!Any || pic.Length == 0) return;
        Picture(on ? Look() : null, pic, Get("game_type_picture_at", "0 0 100 100"));
    }

    static void Picture(CMode m, string pic, string box) {
        try {
            Files.Board(rt, m, m == null ? null
                : new List<KeyValuePair<string, int[]>> { new KeyValuePair<string, int[]>(pic, Files.Box(box)) });
        } catch (Exception e) { Loader.Log("game types: picture " + pic + ": " + e.Message); }
    }

    // ------------------------------------------------------------------ the game
    public static void GameStart(CMode pick) {
        while (made.Count > 0) Enter("a new game started");     // Start came before the initials: kept as typed
        foreach (var t in tables) t.Lit = -1;
        Hide();
        had.Clear(); best.Clear();
        Game = pick;
        Over = pick != null && pick.Get("game_over", "no").Trim().ToLowerInvariant() == "yes";
        if (pick != null) Loader.Log("game type: \"" + pick.Get("game_type", "") + "\" picked" + (Over ? " - each player has one ball at it" : ""));
    }

    // a game type that is not the whole game starts on each player's first ball
    public static void BallStart(PadRuntime r) {
        if (Game == null || Over || Glue.Ball() != 1 || Game.Running || !had.Add(Glue.Player())) return;
        r.StartMode(Game);
    }

    // nothing brings the ball back, and no more balls are owed
    public static void NoExtra() {
        try { if (Glue.ExtraBallsLeft() > 0) { Glue.NoExtra(); Loader.Log("game type: the extra ball is not played, each player has one ball"); } }
        catch (Exception e) { Loader.Log("game type: extra balls: " + e.Message); }
    }

    // a run of a mode ended: a game type's counts in its own game only, any other mode's in every game but a practice game
    public static void Ran(CMode m) {
        var t = tables.FirstOrDefault(x => x.M == m);
        if (t == null || (Typed(m) ? m != Game : Practice.Game != null)) return;
        Dictionary<int, long> by;
        if (!best.TryGetValue(t, out by)) best[t] = by = new Dictionary<int, long>();
        long was;
        by.TryGetValue(m.RunPlayer, out was);
        by[m.RunPlayer] = Math.Max(was, m.Total);
    }

    public static void GameEnd() {
        // the places left once all the players' totals are in; a player is asked for the initials once, for all of them
        var all = new List<Made>();
        foreach (var t in tables) {
            Dictionary<int, long> by;
            if (!best.TryGetValue(t, out by)) continue;
            var rows = t.Rows.ToList();
            foreach (var x in by.OrderBy(k => k.Key)) ScoreTable.Put(rows, x.Value, "\n" + x.Key, t.Places);
            foreach (var x in by.OrderBy(k => k.Key)) {
                int i = rows.FindIndex(y => y.Value == "\n" + x.Key);
                Loader.Log("score table: player " + (x.Key + 1) + "'s " + x.Value + (i >= 0 ? " makes place " + (i + 1) : " makes no place") + " of \"" + t.M.Name + "\"");
                if (i >= 0) all.Add(new Made { T = t, Player = x.Key, Place = i, Total = x.Value });
            }
        }
        foreach (var g in all.GroupBy(x => x.Player).OrderBy(g => g.Key)) made.Add(g.OrderBy(x => x.Place).ToList());
        best.Clear();
        Game = null; Over = false;
        Begin();
    }

    // ------------------------------------------------------------------ the tables and the initials, in attract
    static void Begin() { typed = ""; at = 0; drawn = ""; lDown = rDown = -1f; both = false; last = Wall(); }

    // the first player's places go into their tables, as typed so far
    static void Enter(string why) {
        var x = made[0];
        made.RemoveAt(0);
        string who = typed.Trim().Length > 0 ? typed.Trim() : "---";
        foreach (var y in x) {
            int i = ScoreTable.Put(y.T.Rows, y.Total, who, y.T.Places);
            if (i < 0) continue;
            y.T.Lit = i;
            Loader.Log("score table: player " + (y.Player + 1) + "'s " + y.Total + " entered as \"" + who + "\": place " + (i + 1) + " of \"" + y.T.M.Name + "\" (" + why + ")");
            y.T.Save();
        }
        Begin();
        if (made.Count > 0) return;
        if (panel != null) panel.Show(false);
        ShowLit();
    }

    // the next table with a new place, once, with that place lit -> whether there was one
    static bool ShowLit() {
        var t = tables.FirstOrDefault(x => x.Lit >= 0);
        if (t == null) return false;
        int i = t.Lit;
        t.Lit = -1;
        Show(t, i);
        return true;
    }

    static void Show(ScoreTable t, int mark) {
        if (t.Rows.Count == 0) return;
        cur = t; lit = mark; until = Wall() + t.Secs;
        Loader.Log("score table: \"" + t.M.Name + "\" shown (" + t.Rows.Count + " places)");
        string pic = t.M.Get("score_table_picture", "").Trim();
        if (pic.Length > 0) Picture(t.M, pic, t.M.Get("score_table_picture_at", "0 0 100 100"));
        if (sheet == null) sheet = new TablePanel();
        sheet.Set(t, lit);
    }

    static void Hide() {
        if (panel != null) panel.Show(false);
        drawn = "";
        if (cur == null) return;
        cur.Next = Wall() + cur.Every;
        gap = Wall() + Math.Min(First, cur.Every);              // the game's own attract, between two tables
        if (cur.M.Get("score_table_picture", "").Trim().Length > 0) Picture(null, "", "");
        cur = null;
        sheet.Show(false);
    }

    // once a frame, after the menu
    public static void Tick() {
        if (tables.Count == 0) return;
        float now = Wall();
        bool attract = PadRuntime.Attract;
        if (!attract || PadVideo.Any() || PadPage.IsOpen || Practice.IsOpen || Coop.Up) {
            Hide();
            inside = inside && attract;
            last = now;
            return;
        }
        if (!inside) { inside = true; foreach (var t in tables) t.Next = now + First; }
        if (made.Count > 0) { PadAttract.Drop("a player's initials"); Pick(now); return; }
        if (cur != null) { if (now >= until) Hide(); return; }
        if (tables.Any(x => x.Lit >= 0)) { PadAttract.Drop("a score table with a new place"); ShowLit(); return; }
        string champs = Get("attract_champions", "on").ToLowerInvariant();
        if (PadAttract.Up || champs == "off" || champs == "no" || now < gap) return;     // off: a table shows only when a place was just made
        foreach (var t in tables.OrderBy(x => x.Next).ToList()) {       // the one that has waited longest first
            if (now < t.Next) continue;
            t.Next = now + t.Every;
            Show(t, -1);
            if (cur != null) return;
        }
    }

    // the initials: left and right flipper step through the letters, both together take one
    static void Pick(float now) {
        if (!PadPage.IsReady) { Enter("no flipper buttons"); return; }
        bool l = Glue.SwitchHeld(PadPage.LeftSw), r = Glue.SwitchHeld(PadPage.RightSw);
        int move = 0;
        if (l && r) both = true;
        if ((l && lDown < 0f) || (r && rDown < 0f)) { last = now; step = now + Repeat; }
        else if (!both && l != r && now >= step) { step = now + Step; last = now; move = r ? 1 : -1; }
        if (!l && !r && (lDown >= 0f || rDown >= 0f)) {
            if (both) {
                both = false;
                if (Take()) return;
            } else if (now - Math.Max(lDown, rDown) < Repeat) move = rDown >= 0f ? 1 : -1;
        }
        lDown = l ? (lDown >= 0f ? lDown : now) : -1f;
        rDown = r ? (rDown >= 0f ? rDown : now) : -1f;
        at = (at + move + Letters.Length) % Letters.Length;
        if (now - last >= Idle) { Enter((int)Idle + " s with no press"); return; }
        Ask();
    }

    // the letter shown -> true when that was the third
    static bool Take() {
        char c = Letters[at];
        if (c == '<') typed = typed.Length > 0 ? typed.Substring(0, typed.Length - 1) : "";
        else typed += c;
        if (typed.Length < 3) return false;
        Enter("all three letters");
        return true;
    }

    static void Ask() {
        var x = made[0][0];
        string key = x.Player + "|" + typed + "|" + at;
        if (key == drawn) return;
        drawn = key;
        var look = new CMode { File = x.T.M.File, Name = x.T.M.Name };
        foreach (var kv in x.T.M.K) look.K[kv.Key] = kv.Value;
        foreach (var k in new[] { "panel_at", "title_at", "value_at", "timer_at" }) look.K.Remove(k);
        look.K["panel"] = "middle";
        look.Title = "PLAYER " + (x.Player + 1) + " - PLACE " + (x.Place + 1);
        var three = new string[3];
        for (int i = 0; i < 3; i++)
            three[i] = i < typed.Length ? typed[i].ToString() : i > typed.Length ? "-" : "[" + (Letters[at] == ' ' ? '_' : Letters[at]) + "]";
        if (panel == null) panel = new Panel();
        panel.Page(look, string.Join("  ", three), "FLIPPERS: CHOOSE   BOTH: TAKE IT");
    }
}

// a score table: its heading in the top fifth of its box, a row a place under it
public class TablePanel {
    readonly GameObject root;
    GameObject box;

    public TablePanel() {
        root = new GameObject("PadModesTable");
        UnityEngine.Object.DontDestroyOnLoad(root);
        var c = root.AddComponent<Canvas>();
        c.renderMode = RenderMode.ScreenSpaceOverlay;
        c.sortingOrder = 30000;
        var sc = root.AddComponent<CanvasScaler>();
        sc.uiScaleMode = CanvasScaler.ScaleMode.ScaleWithScreenSize;
        sc.referenceResolution = new Vector2(1920, 1080);
    }

    public void Show(bool on) { root.SetActive(on); }

    // x y w h in percent of `on`, from its top left
    static RectTransform Place(GameObject g, Transform on, float x, float y, float w, float h) {
        g.transform.SetParent(on, false);
        var r = g.GetComponent<RectTransform>() ?? g.AddComponent<RectTransform>();
        r.anchorMin = new Vector2(x / 100f, 1f - (y + h) / 100f);
        r.anchorMax = new Vector2((x + w) / 100f, 1f - y / 100f);
        r.offsetMin = r.offsetMax = Vector2.zero;
        return r;
    }

    TMPro.TextMeshProUGUI Text(string s, string font, Color c, TMPro.TextAlignmentOptions how, float x, float y, float w, float h) {
        var g = new GameObject("text");
        Place(g, box.transform, x, y, w, h);
        var t = g.AddComponent<TMPro.TextMeshProUGUI>();
        var f = Port.Font(font);
        if (f != null) t.font = f;
        t.color = c;
        t.alignment = how;
        t.enableWordWrapping = false;
        t.enableAutoSizing = true;
        t.fontSizeMin = 8;
        t.fontSizeMax = 200;
        t.text = "<noparse>" + s + "</noparse>";
        return t;
    }

    public void Set(ScoreTable t, int lit) {
        Show(true);
        if (box != null) UnityEngine.Object.Destroy(box);
        var m = t.M;
        int[] b = Files.Box(m.Get("score_table_at", "20 8 60 84"));
        box = new GameObject("box");
        var img = box.AddComponent<Image>();
        Place(box, root.transform, b[0], b[1], b[2], b[3]);
        img.color = Panel.Colour(m.Get("score_table_panel_color", "000000c8"));
        Color line = Panel.Colour(m.Get("score_table_line_color", m.Get("value_color", "ffdc00")));
        string font = m.Get("score_table_font_line", m.Get("font_value", ""));
        Text(m.Get("score_table_title", m.Name.ToUpperInvariant() + " HIGH SCORES").Trim(), m.Get("score_table_font_title", m.Get("font_title", "")),
             Panel.Colour(m.Get("score_table_title_color", m.Get("title_color", "ffffff"))), TMPro.TextAlignmentOptions.Center, 4, 3, 92, 14);
        // the canvas is 1920 wide whatever the screen, and as high as the screen's shape makes it
        float w = 1920f * b[2] / 100f, h = 1920f * Screen.height / Math.Max(1, Screen.width) * b[3] / 100f;
        float row = 76f / t.Places, size = Math.Min(Math.Min(h * row / 100f * 0.68f, h * 0.12f), w * 0.055f);
        for (int i = 0; i < t.Rows.Count; i++) {
            Color c = i != lit ? line : line == Color.white ? Panel.Colour("ffdc00") : Color.white;
            float y = 20f + row * i;
            var cells = new[] {
                Text((i + 1) + ".", font, c, TMPro.TextAlignmentOptions.MidlineLeft, 5, y, 12, row),
                Text(t.Rows[i].Value, font, c, TMPro.TextAlignmentOptions.MidlineLeft, 18, y, 22, row),
                Text(t.Rows[i].Key.ToString("N0", CultureInfo.InvariantCulture), font, c, TMPro.TextAlignmentOptions.MidlineRight, 41, y, 54, row)
            };
            foreach (var x in cells) { x.fontSizeMin = 1; x.fontSizeMax = size; }
        }
    }
}

}
