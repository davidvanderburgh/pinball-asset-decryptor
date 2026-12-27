"""PAD-2577: a theme with dates on the other makers' games.  Five runtimes put it on: Python (P-ROC games), C (Pinball
Brothers, Unity's drawing half, Jersey Jack), C# (Unity), Godot script and the shell script in front of apiav.  Each is run here
through the same stories, day by day, and held to one model of the rule made on core/theme_dates.py."""
import datetime
import glob
import importlib.util
import os
import random
import re
import shutil
import subprocess
import sys

import pytest

from pinball_decryptor.core import staged_changes, theme_dates as TD
from pinball_decryptor.plugins import mode_themes as MT
from pinball_decryptor.plugins.stern import scene_variants as SV

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EMU = os.path.join(ROOT, "tools", "jjp_emu")
UNITY = os.path.join(ROOT, "tools", "spooky_emu", "modes", "unity")
GD = os.path.join(ROOT, "tools", "spooky_emu", "modes", "godot", "pad_modes.gd")
PROC = os.path.join(ROOT, "tools", "spooky_emu", "modes", "proc", "padmodes_proc.py")
AVTHEME = os.path.join(ROOT, "tools", "proc_modes", "avtheme.sh")
THEMES = MODES = 5
#: {theme: dates}, and {theme: music mode}
CALENDARS = [
    ({2: ("12-01", "12-31"), 3: ("12-14", "12-14"), 4: ("12-20", "01-05")}, {2: 2, 3: 3, 5: 4}),
    ({2: ("02-29", "02-29"), 3: ("02-20", "03-01"), 5: ("10-31", "10-31")}, {3: 2, 4: 2}),
    ({4: ("01-01", "12-31"), 2: ("02-29", "02-28"), 3: ("07-04", "07-04")}, {4: 5, 3: 1}),
]


def _dates(cal):
    return {t: {"from": a, "to": b} for t, (a, b) in cal.items()}


def _num(d):
    return d.year * 10000 + d.month * 100 + d.day


class Model:
    """The rule, written once more the plain way."""
    def __init__(self, cal, music):
        self.dates, self.music = _dates(cal), music

    def start(self, today, theme, mode, skip, mskip):
        self.clock = today.year >= 2024
        self.runs = {t: _num(TD.began(d, today)) for t, d in self.dates.items() if TD.began(d, today)} if self.clock else {}
        live = lambda s: {t: d for t, d in s.items() if self.runs.get(t) == d} if self.clock else dict(s)  # noqa: E731
        self.skip, self.mskip = live(skip), live(mskip)
        self.kept, self.mkept, self.at, self.mode, self.wore, self.auto = theme, mode, theme, mode, 0, 0
        self.on = TD.showing({t: d for t, d in self.dates.items() if t not in self.skip}, today) if self.clock else 0
        if self.on:
            self.at = self.on
            if self.on in self.music and self.on not in self.mskip:
                self.mode = self.wore = self.auto = self.music[self.on]

    def row(self, t):
        if t == self.at:
            return
        self.at = t
        if t in self.music:
            self.mode = self.auto = self.music[t]
        elif self.on and self.mode == self.auto:
            self.mode = self.mkept

    def saved(self):
        theme, mode, skip, mskip = self.at, self.mode, dict(self.skip), dict(self.mskip)
        if self.on and self.at == self.on:
            theme = self.kept
        elif self.on:
            skip.update(self.runs)
        if self.on and self.wore and self.at == self.on:
            if mode == self.wore:
                mode = self.mkept
            else:
                mskip.update(self.runs)
        return theme, mode, skip, mskip


def _text(skip):
    return ",".join("%d:%d" % r for r in sorted(skip.items())) or "-"


def _story():
    """(the lines a port is given, what it must say after each): C starts a calendar, S a game, R and M move a row."""
    rnd, ops, want = random.Random(2577), [], []
    for cal, music in CALENDARS:
        ops.append("C")
        ops += ["D %d %d %d" % (t, TD.day(d["from"]), TD.day(d["to"])) for t, d in TD.order(_dates(cal))]
        ops += ["U %d %d" % x for x in sorted(music.items())]
        m = Model(cal, music)
        saved = (1, 1, {}, {})
        first = datetime.date(2027, 7, 1)
        days = [first + datetime.timedelta(i) for i in range(366 + 250)]         # over a new year and a 29 February
        for y in (2070 - 100, 2023, 2100):
            days += [datetime.date(y, 12, 25), datetime.date(y, 2, 28), datetime.date(y, 3, 1)]
        for day in days:
            m.start(day, *saved)
            ops.append("S %d %d %d %s %s" % (_num(day), saved[0], saved[1], _text(saved[2]), _text(saved[3])))
            want.append((m.at, m.mode) + m.saved())
            for _ in range(rnd.choice((0, 0, 0, 0, 0, 1, 2, 3))):
                n = rnd.randint(1, THEMES)
                if rnd.random() < .35:
                    m.row(n)
                    ops.append("R %d" % n)
                else:
                    m.mode = n
                    ops.append("M %d" % n)
                want.append((m.at, m.mode) + m.saved())
            saved = m.saved()
            if rnd.random() < .05:
                saved = (rnd.randint(1, THEMES), rnd.randint(1, MODES), {}, {})
    return ops, ["%d %d %d %d %s %s" % (w[:4] + (_text(w[4]), _text(w[5]))) for w in want]


OPS, WANT = _story()


def _held(got):
    got = [x.strip() for x in got if x.strip()]
    n = 0
    for op in OPS:
        if op[0] in "SRM":
            assert got[n:n + 1] == [WANT[n]], "%r (line %d)" % (op, n)
            n += 1
    assert len(got) == n


def test_the_stories_wear_themes_and_pick_over_them():
    assert len({w.split()[0] for w in WANT}) == THEMES and sum(w.split()[4] != "-" for w in WANT) > 100
    assert sum(w.split()[5] != "-" for w in WANT) > 20


# ---- what is written for the machine -----------------------------------------------------------------------------
def _project(tmp_path, dated=True):
    p = str(tmp_path / ("p%d" % dated))
    os.makedirs(p)
    staged_changes.save(p, {})
    SV.set_themes_on(p, True)
    for t in ("Christmas", "Birthday", "Party"):
        SV.add_set(p, t)
    if dated:
        SV.set_dates(p, 2, {"from": "12-01", "to": "12-31"})
        SV.set_dates(p, 3, {"from": "02-29", "to": "02-29"})
    return p


def test_the_dates_are_written_the_shortest_first(tmp_path):
    p = _project(tmp_path)
    assert MT.date_lines(p, 4) == ["dates\t3\t0229\t0229", "dates\t2\t1201\t1231"]
    assert MT.date_lines(p, 2) == ["dates\t2\t1201\t1231"]          # a theme the machine is not given has no dates
    assert MT.date_lines(_project(tmp_path, False), 4) == []


# ---- Python: American Pinball, Rick and Morty, The Big Lebowski ------------------------------------------------------------
def test_python_wears_the_day_s_theme(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("padmodes_proc_2577", PROC)
    P = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(P)
    monkeypatch.setattr(P, "log", lambda *a: None)
    today, real = [None], P.time

    class Clock:
        def __getattr__(self, k):
            return getattr(real, k)

        def localtime(self, *_a):
            return today[0].timetuple()
    monkeypatch.setattr(P, "time", Clock())
    cfg, got, fresh_th, fresh_cal = [], [], repr(P.TH), repr(P.CAL)
    settings = tmp_path / "pad_settings.cfg"
    monkeypatch.setattr(P, "settings_path", lambda _d: str(settings))
    import ast
    P.SND["cfg"], P.LEVELS["path"] = {"names": ["m%d" % i for i in range(MODES)]}, str(settings)

    def say():
        d = P.parse(P.theme_settings_text() + P.cal_music_text(P.SND["mode"]))
        got.append(" ".join([str(P.TH["at"]), str(P.SND["mode"]), d["theme"], d["musicmode"], d.get("theme_skip", "-"),
                             d.get("music_skip", "-")]))
    for op in OPS:
        a = op.split()
        if a[0] == "C":
            cfg = ["names\t%d\t%s" % (THEMES, "|".join("t%d" % i for i in range(THEMES)))]
        elif a[0] == "D":
            cfg.append("dates\t%s\t%04d\t%04d" % (a[1], int(a[2]), int(a[3])))
        elif a[0] == "U":
            cfg.append("music\t%s\t%s" % (a[1], a[2]))
        elif a[0] == "S":
            (tmp_path / "themes.cfg").write_text("\n".join(cfg) + "\n")
            settings.write_text("theme = %s\nmusicmode = %s\n" % (a[2], a[3])
                                + ("theme_skip = %s\n" % a[4]) * (a[4] != "-") + ("music_skip = %s\n" % a[5]) * (a[5] != "-"))
            today[0] = datetime.datetime.strptime(a[1], "%Y%m%d")
            P.TH.update(ast.literal_eval(fresh_th))
            P.CAL.update(ast.literal_eval(fresh_cal))
            assert P.load_themes(str(tmp_path))
            P.load_sound_rows()
            say()
        else:
            if a[0] == "R" and int(a[1]) != P.TH["at"]:
                P.th_put(int(a[1]) - 1)
            elif a[0] == "M":
                P.SND["mode"] = int(a[1])
            say()
    _held(got)


# ---- C: Pinball Brothers' and Jersey Jack's pages, and every program that opens the pictures ---------------------------------
C_MAIN = r"""
#include <time.h>
static time_t fake;
#define time(p) fake
#include "padthemes.h"
static struct cal C; static int music[9], at, mode;
static void say_(const char *state)
{
    unsigned s[9], m[9]; char a[200], b[200];
    int k = cal_keep(&C, at, s), km = cal_keep_music(&C, at, mode, m);
    cal_text(s, a, sizeof a); cal_text(m, b, sizeof b);
    FILE *f = fopen(state, "w"); fprintf(f, "%d %s\n", k, a); fclose(f);
    if (pth_now() != at) printf("the drawing program wears %d: ", pth_now());
    printf("%d %d %d %d %s %s\n", at, mode, k, km, *a ? a : "-", *b ? b : "-");
}
int main(int c, char **v)
{
    char ln[300], x[200], y[200], cfg[2000] = ""; int a, b, d; unsigned day; (void)c;
    snprintf(pth_state, sizeof pth_state, "%s", v[1]);
    while (fgets(ln, sizeof ln, stdin)) {
        if (*ln == 'C') { *cfg = 0; memset(music, 0, sizeof music); }
        else if (*ln == 'D') { sscanf(ln, "D %d %d %d", &a, &b, &d); sprintf(cfg + strlen(cfg), "dates\t%d\t%04d\t%04d\n", a, b, d); }
        else if (*ln == 'U') { sscanf(ln, "U %d %d", &a, &b); music[a] = b; }
        else if (*ln == 'S') {
            struct tm t = {0};
            if (sscanf(ln, "S %u %d %d %199s %199s", &day, &at, &mode, x, y) != 5) return 2;
            t.tm_year = day / 10000 - 1900; t.tm_mon = day / 100 % 100 - 1; t.tm_mday = day % 100; t.tm_hour = 12; t.tm_isdst = -1;
            fake = mktime(&t);
            memset(&C, 0, sizeof C);
            char all[2000], *p = all, *q; strcpy(all, cfg);
            while ((q = strchr(p, '\n'))) { *q = 0; if (!cal_line(&C, p)) return 3; p = q + 1; }
            cal_clock(&C); cal_skips(&C, x, C.skip); cal_skips(&C, y, C.mskip);
            pth_cal = C;
            at = cal_start(&C, at, &mode, music, 5);
            say_(v[1]);
        }
        else if (*ln == 'R') { sscanf(ln, "R %d", &a); if (a != at) { at = a; mode = cal_music(&C, at, mode, music, 5); } say_(v[1]); }
        else if (*ln == 'M') { sscanf(ln, "M %d", &mode); say_(v[1]); }
    }
    return 0;
}
"""


@pytest.mark.skipif(sys.platform == "win32" or not shutil.which("gcc"), reason="needs gcc")
def test_c_wears_the_day_s_theme_on_the_page_and_in_the_pictures(tmp_path):
    (tmp_path / "t.c").write_text(C_MAIN, encoding="utf-8")
    exe = str(tmp_path / "t")
    subprocess.run(["gcc", "-Wall", "-Wno-unused-function", "-Wno-unused-variable", "-I", EMU, "-o", exe, str(tmp_path / "t.c")], check=True)
    got = subprocess.run([exe, str(tmp_path / "state")], input="\n".join(OPS) + "\n", capture_output=True, text=True, check=True)
    _held(got.stdout.splitlines())


# ---- C: Jersey Jack, where the two rows are the game's own settings, a file each ------------------------------------------------
JJP_MAIN = r"""
#include <errno.h>
#include <fcntl.h>
#include <stdarg.h>
#include <sys/stat.h>
#include <time.h>
static time_t fake;
#define time(p) fake
#include "padcalendar.h"
#define fsync(fd) 0          /* thousands of starts: no waiting for the disk */
#define TH_NAMES 8
#define TH_NAME 24
static struct cal pth_cal;
static char th_names[TH_NAMES][TH_NAME] = {"a", "b", "c", "d", "e"};
static int th_n = 5, th_music[TH_NAMES + 1], ps_nmodes = 5;
static void lg(const char *f, ...) { (void)f; }
%s
static void say_(void)
{
    char p[600], a[200], b[200]; int r, t, m, k;
    th_dates_path(p, sizeof p);
    FILE *f = fopen(p, "r");
    if (!f || fscanf(f, "%%d %%d %%199s %%d %%d %%199s", &r, &t, a, &m, &k, b) != 6) { puts("no picks kept"); return; }
    fclose(f);
    printf("%%d %%d %%d %%d %%s %%s\n", th_adj_read("theme"), th_adj_read("musicmode"), t, k, a, b);
}
int main(void)
{
    char ln[300], x[200], y[200], cfg[2000] = "", p[600]; int a, b, d; unsigned day;
    th_dates_path(p, sizeof p);
    while (fgets(ln, sizeof ln, stdin)) {
        int at = th_adj_read("theme"), mode = th_adj_read("musicmode");
        if (*ln == 'C') { *cfg = 0; memset(th_music, 0, sizeof th_music); unlink(p); }
        else if (*ln == 'D') { sscanf(ln, "D %%d %%d %%d", &a, &b, &d); sprintf(cfg + strlen(cfg), "dates\t%%d\t%%04d\t%%04d\n", a, b, d); }
        else if (*ln == 'U') { sscanf(ln, "U %%d %%d", &a, &b); th_music[a] = b; }
        else if (*ln == 'S') {
            struct tm t = {0};
            if (sscanf(ln, "S %%u %%d %%d %%199s %%199s", &day, &at, &mode, x, y) != 5) return 2;
            t.tm_year = day / 10000 - 1900; t.tm_mon = day / 100 %% 100 - 1; t.tm_mday = day %% 100; t.tm_hour = 12; t.tm_isdst = -1;
            fake = mktime(&t);
            char u[200], v[200]; int r, k, mr, m;
            FILE *f = fopen(p, "r");
            int same = f && fscanf(f, "%%d %%d %%199s %%d %%d %%199s", &r, &k, u, &mr, &m, v) == 6 && k == at && m == mode && !strcmp(u, x) && !strcmp(v, y);
            if (f) fclose(f);
            if (!same) { unlink(p); th_adj_write("theme", at); th_adj_write("musicmode", mode); }      /* the story starts over */
            memset(&pth_cal, 0, sizeof pth_cal);
            char all[2000], *q = all, *e; strcpy(all, cfg);
            while ((e = strchr(q, '\n'))) { *e = 0; if (!cal_line(&pth_cal, q)) return 3; q = e + 1; }
            cal_clock(&pth_cal);
            th_calendar();
            say_();
        }
        else if (*ln == 'R' || *ln == 'M') {               /* as th_watch does */
            int n = atoi(ln + 2);
            if (*ln == 'M') mode = n;
            else if (n != at) { at = n; mode = cal_music(&pth_cal, at, mode, th_music, 5); }
            th_adj_write("theme", at); th_adj_write("musicmode", mode); th_keep(at, mode);
            say_();
        }
    }
    /* the project's dates are taken away: the row goes back to the operator's own, and nothing is left behind */
    memset(&pth_cal, 0, sizeof pth_cal);
    unlink(p); th_adj_write("theme", 1); pth_cal.n = 1; pth_cal.d[0].t = 3; pth_cal.d[0].from = 101; pth_cal.d[0].to = 1231;
    fake = 1893456000; cal_clock(&pth_cal); th_calendar();
    if (th_adj_read("theme") != 3) return 4;
    pth_cal.n = 0; th_calendar();
    return th_adj_read("theme") == 1 && access(p, F_OK) ? 0 : 5;
}
"""


@pytest.mark.skipif(sys.platform == "win32" or not shutil.which("gcc"), reason="needs gcc")
def test_jersey_jack_puts_the_day_s_theme_in_the_row_and_keeps_the_pick(tmp_path):
    with open(os.path.join(EMU, "jjpmodes.c"), encoding="utf-8") as f:
        src = f.read()
    part = src[src.index("static int seed_mkdirs(char *p);"):src.index("/* A theme picked in the menu brings its music mode")]
    part += re.search(r"(?ms)^static int seed_mkdirs\(char \*p\)\n.*?^}", src).group(0)
    (tmp_path / "t.c").write_text(JJP_MAIN % part, encoding="utf-8")
    exe = str(tmp_path / "t")
    subprocess.run(["gcc", "-D_GNU_SOURCE", "-Wall", "-Wno-unused-function", "-I", EMU, "-include", "unistd.h",
                    "-o", exe, str(tmp_path / "t.c")], check=True)
    got = subprocess.run([exe], input="\n".join(OPS) + "\n", capture_output=True, text=True,
                         env=dict(os.environ, JJPEDIR=str(tmp_path / "gen1"), GAMENAME="wonka", JJP_MODS_PERM=str(tmp_path / "perm")))
    assert got.returncode == 0, got.returncode
    _held(got.stdout.splitlines())


def test_jersey_jack_settles_the_day_before_the_game_reads_its_settings():
    with open(os.path.join(EMU, "jjpmodes.c"), encoding="utf-8") as f:
        src = f.read()
    init = src[src.rindex("cc_early();"):]
    assert init.index("ps_load(moddir);") < init.index("th_load();") < init.index("seed_defaults();") < init.index("th_calendar();")


# ---- C#: Spooky's Unity games --------------------------------------------------------------------------------------------
CS_MAIN = """
using System; using System.Collections.Generic; using System.Globalization;
static class T {
    static int at, mode;
    static void Say() {
        string a, b; int k = PadCalendar.Keep(at, out a), m = PadCalendar.KeepMusic(at, mode, out b);
        Console.WriteLine(at + " " + mode + " " + k + " " + m + " " + (a == "" ? "-" : a) + " " + (b == "" ? "-" : b));
    }
    static void Main() {
        var music = new Dictionary<int, int>(); string ln;
        while ((ln = Console.ReadLine()) != null) {
            var p = ln.Trim().Split(' ');
            if (p[0] == "C") { PadCalendar.Dates.Clear(); music.Clear(); }
            else if (p[0] == "D") PadCalendar.Dates.Add(new PadCalendar.Run { Theme = int.Parse(p[1]), From = int.Parse(p[2]), To = int.Parse(p[3]) });
            else if (p[0] == "U") music[int.Parse(p[1])] = int.Parse(p[2]);
            else if (p[0] == "S") {
                PadCalendar.Music = PadCalendar.Auto = 0;
                at = PadCalendar.Start(DateTime.ParseExact(p[1], "yyyyMMdd", CultureInfo.InvariantCulture), int.Parse(p[2]), p[4], p[5]);
                mode = PadCalendar.StartMusic(int.Parse(p[3]), music, 5); PadCalendar.Said(); Say();
            }
            else if (p[0] == "R") { int t = int.Parse(p[1]); if (t != at) { at = t; mode = PadCalendar.MusicFor(at, mode, music, 5); } Say(); }
            else if (p[0] == "M") { mode = int.Parse(p[1]); Say(); }
        }
    }
}
"""


@pytest.mark.skipif(sys.platform == "win32" or not (shutil.which("mcs") and shutil.which("mono")), reason="needs mono")
def test_unity_wears_the_day_s_theme(tmp_path):
    (tmp_path / "T.cs").write_text(CS_MAIN, encoding="utf-8")
    exe = str(tmp_path / "t.exe")
    subprocess.run(["mcs", "-out:" + exe, str(tmp_path / "T.cs"), os.path.join(UNITY, "PadCalendar.cs")], check=True)
    got = subprocess.run(["mono", exe], input="\n".join(OPS) + "\n", capture_output=True, text=True, check=True)
    _held(got.stdout.splitlines())


def test_unity_is_built_with_its_calendar():
    with open(os.path.join(UNITY, "build.sh"), encoding="utf-8") as f:
        assert "PadCalendar.cs" in f.read()


# ---- Godot: Barrels of Fun and Looney Tunes ---------------------------------------------------------------------------------
GD_TOP = """extends SceneTree
var QH_YEAR := 2024
var th := 1
var th_names := ["a", "b", "c", "d", "e"]
var th_music := {}
var snd := {"names": ["1", "2", "3", "4", "5"]}
var snd_mode := 1
var now := {}
func plog(_t: String) -> void:
	pass
func _snd_apply() -> void:
	pass
func snd_rows_on() -> bool:
	return true
"""
GD_END = """
func said(text: String, key: String) -> String:
	for l in text.split("\\n"):
		if l.begins_with(key + " = "):
			return l.substr(key.length() + 3)
	return "-"
func say(out: Array) -> void:
	var a := _cal_theme_text()
	var b := _cal_music_text()
	out.append("%d %d %s %s %s %s" % [th, snd_mode, said(a, "theme"), said(b, "musicmode"), said(a, "theme_skip"), said(b, "music_skip")])
func _init() -> void:
	var out := []
	var dates := []
	for ln in FileAccess.get_file_as_string("res://ops.txt").split("\\n", false):
		var p := ln.split(" ")
		match p[0]:
			"C":
				dates = []
				th_music = {}
			"D":
				dates.append([p[1].to_int(), p[2].to_int(), p[3].to_int()])
			"U":
				th_music[p[1].to_int()] = p[2].to_int()
			"S":
				cal_dates = dates.duplicate()
				cal_today = 0
				cal_on = 0
				cal_music = 0
				cal_auto = 0
				cal_skip = {}
				cal_mskip = {}
				var d := p[1].to_int()
				now = {"year": int(d / 10000.0), "month": int(d / 100.0) % 100, "day": d % 100}
				th = p[2].to_int()
				snd_mode = p[3].to_int()
				_cal_start({"theme_skip": "" if p[4] == "-" else p[4], "music_skip": "" if p[5] == "-" else p[5]})
				say(out)
			"R":
				th_put(p[1].to_int())
				say(out)
			"M":
				snd_mode = p[1].to_int()
				say(out)
	var f := FileAccess.open("res://out.txt", FileAccess.WRITE)
	f.store_string("\\n".join(out))
	f.close()
	quit()
"""


def _godot():
    found = sorted(glob.glob("/opt/Godot_v4*_linux.x86_64")) if sys.platform != "win32" else []
    return os.environ.get("PAD_GODOT") or shutil.which("godot") or shutil.which("godot4") or (found[-1] if found else None)


@pytest.mark.skipif(not _godot(), reason="Godot is not installed here")
def test_godot_wears_the_day_s_theme(tmp_path):
    with open(GD, encoding="utf-8") as f:
        src = f.read()
    cal = src[src.index("var cal_dates := []"):src.index("func th_rows_on()")]
    clock = "Time.get_datetime_dict_from_system()"
    assert cal.count(clock) == 1
    put = re.search(r"(?ms)^func th_put\(.*?(?=^\t_th_apply\(\))", src).group(0)
    (tmp_path / "project.godot").write_text("config_version=5\n", encoding="utf-8")
    (tmp_path / "t.gd").write_text(GD_TOP + cal.replace(clock, "now") + put + GD_END, encoding="utf-8")
    (tmp_path / "ops.txt").write_text("\n".join(OPS), encoding="utf-8")
    got = subprocess.run([_godot(), "--headless", "--path", str(tmp_path), "-s", "res://t.gd"], capture_output=True, text=True,
                         timeout=120, env=dict(os.environ, GODOT_SILENCE_ROOT_WARNING="1"))
    assert (tmp_path / "out.txt").exists(), got.stdout[-2000:] + got.stderr[-2000:]
    _held((tmp_path / "out.txt").read_text(encoding="utf-8").splitlines())


# ---- the shell script in front of apiav (it draws the pictures; the page is the Python above) ------------------------------------
@pytest.mark.skipif(sys.platform == "win32", reason="needs a Linux shell")
def test_the_apiav_script_picks_the_day_s_theme(tmp_path):
    with open(AVTHEME, encoding="utf-8") as f:
        src = f.read()
    part = src[src.index("in_year() {"):src.index("saved() {")]
    (tmp_path / "modes").mkdir()
    sh, want, cal, at = ["pad=%s" % tmp_path, "TAB=$(printf '\\t')", part], [], [], 0
    for op in OPS:
        a = op.split()
        if a[0] == "C":
            cal = []
        elif a[0] == "D":
            cal.append("dates\t%s\t%04d\t%04d" % (a[1], int(a[2]), int(a[3])))
        elif a[0] == "S":
            on = WANT[at].split()
            if at % 3 == 0 or a[4] != "-":
                sh.append("printf '%%b' '%s' > $pad/modes/themes.cfg; today=%s; skip=%s; x=$(worn); x=${x%%:*}; echo ${x:-%s}" % (
                    "".join(x.replace("\t", "\\t") + "\\n" for x in cal), a[1], "" if a[4] == "-" else a[4], a[2]))
                want.append(on[0])
        at += a[0] in "SRM"
    (tmp_path / "t.sh").write_text("\n".join(sh) + "\n", encoding="utf-8", newline="\n")
    got = subprocess.run(["sh", str(tmp_path / "t.sh")], capture_output=True, text=True)
    assert not got.stderr and got.stdout.split() == want


APIAV = [
    ("theme = 1\nmusicmode = 1\n", ["two", "winter"]),                                   # its dates: picture and music
    ("theme = 1\nmusicmode = 1\ntheme_skip = 2:%s\n", ["own", "own"]),                   # picked over
    ("theme = 1\nmusicmode = 1\nmusic_skip = 2:%s\n", ["two", "own"]),                   # only the music picked over
    ("theme = 1\nmusicmode = 1\ntheme_skip = 2:20250101\n", ["two", "winter"]),          # a pick of an earlier year
]


@pytest.mark.skipif(sys.platform == "win32", reason="needs a Linux shell")
def test_apiav_is_given_the_day_s_pictures_and_music(tmp_path):
    """One test, not one a case: the script keeps its folder of links in one place."""
    today = datetime.date.today()
    game, pad = tmp_path / "game", tmp_path / "game" / "pad"
    for d in ("assets/screen", "pad/modes/themes", "pad/modes/sounds"):
        (game / d).mkdir(parents=True)
    (game / "assets/screen/bg.png").write_text("own")
    (game / "assets/song.wav").write_text("own")
    (pad / "modes/themes/a.png").write_text("two")
    (pad / "modes/sounds/w.wav").write_text("winter")
    (pad / "modes/themes.cfg").write_text(
        "names\t2\tA|B\npicture\t2\tassets/screen/bg.png\ta.png\nmusic\t2\t2\ndates\t2\t%s\t%s\n" % ((today.strftime("%m%d"),) * 2))
    (pad / "modes/sounds.cfg").write_text("set\t2\tassets/song.wav\tw.wav\n")
    (pad / "show").write_text('#!/bin/sh\ncat "$2/screen/bg.png"; echo; cat "$2/song.wav"\n')
    os.chmod(pad / "show", 0o755)
    for saved, want in APIAV:
        (game / "pad_settings.cfg").write_text(saved.replace("%s", today.strftime("%Y%m%d")))
        got = subprocess.run(["sh", AVTHEME, str(pad), str(pad / "show"), "-d", str(game / "assets")], capture_output=True, text=True)
        assert got.stdout.split() == want, (saved, got.stderr)


def test_shipped_libraries_run_on_a_machines_older_c_library():
    """glibc 2.38's headers turn sscanf and strtol into __isoc23_*, and a machine's game then dies as it loads them."""
    import glob
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    libs = glob.glob(os.path.join(root, "tools", "spooky_emu", "modes", "unity", "prebuilt", "*.so")) \
        + glob.glob(os.path.join(root, "tools", "padvm", "*.so"))
    assert libs
    for lib in libs:
        with open(lib, "rb") as f:
            assert b"__isoc23_" not in f.read(), lib
    for name in ("padcalendar.h", "padthemes.h", "jjpmodes.c"):         # built on the user's own computer
        with open(os.path.join(root, "tools", "jjp_emu", name), encoding="utf-8") as f:
            assert not re.search(r"\bf?scanf\(|\bsscanf\(", f.read()), name
