"""PAD-2629: the challenge of the week on the makers other than Stern Spike 2. Each one's own runtime code against the real
board server: which mode has the week, when it turns, what a wrong or unset clock does, and the words of the attract card."""
import datetime
import glob
import http.server
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

from pinball_decryptor import mode_board_server as S                    # noqa: E402
from pinball_decryptor.core import weekly as W                          # noqa: E402
from pinball_decryptor.plugins import mode_boards as MB                 # noqa: E402

needs_gcc = pytest.mark.skipif(not (sys.platform.startswith("linux") and shutil.which("gcc")),
                               reason="the harness builds with gcc on Linux")
ROWS = [MB.mode("a", "Scoop Dash", "a" * 16), MB.mode("b", "Ramp Rush", "b" * 16)]
URL = "http://192.168.1.60:8091/"
SUNDAY = datetime.date(2027, 1, 3)
SUN = time.mktime((2027, 1, 3, 12, 0, 0, 0, 0, -1))
WEEK = W.week_of(SUNDAY)


class League:
    """A real board server on a free port whose clock stands on a Sunday, and the cfg of a machine that joined."""

    def __init__(self, tmp_path):
        self.off, self.posts = SUN - time.time(), []
        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), None)
        self.url = "http://127.0.0.1:%d/" % self.srv.server_port
        b = MB.new_weekly_board("Friday league", ROWS, URL, SUNDAY)
        self.id = b["id"]
        joined = MB.join(None, MB.check_invite(MB.invite(b, "Shop")))
        self.key = joined["boards"][0][MB.SECRET]
        path = str(tmp_path / "board.json")
        MB.save_board(path, b)
        self.boards = S.Boards([path], str(tmp_path / "state.json"), lambda: time.time() + self.off)
        take = self.boards.take

        def seen(body, sign):
            r = take(body, sign)
            self.posts.append((r[0], json.loads(body)))
            return r
        self.boards.take = seen
        self.srv.RequestHandlerClass = S.make_handler(self.boards)
        self.cfg = "off\ntitle T 1.0\nport t 1.0\n" + "".join(ln + "\n" for ln in MB.cfg_lines(joined, ROWS, True)).replace(
            URL, self.url)                                  # (the app takes no address that is the machine itself)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()


@pytest.fixture
def league(tmp_path):
    s = League(tmp_path)
    yield s
    s.close()


def shift(days=0):
    return "shift %d\n" % round(SUN - time.time() + days * 86400)


# ---- the C runtimes: Jersey Jack, Pinball Brothers -------------------------------------------------------------------
@pytest.fixture(scope="module")
def built(tmp_path_factory):
    d, out = tmp_path_factory.mktemp("h"), {}
    for k in ("jjp", "pb"):
        out[k] = str(d / k)
        subprocess.run(["gcc", "-O1", "-Wall", "-Wextra", "-Wno-unused-function", "-Werror", "-o", out[k],
                        os.path.join(ROOT, "tests", "%s_feed_harness.c" % k), "-lpthread"], check=True)
    return out


GAME = {"jjp": ("start\nball 1\n", "score 1 9000\nattract\n"),
        "pb": ("tick 1 0 0 1 1 1\nsleep 600\ntick 1 0 0 1 1 1\n", "score 1 9000\ntick 1 0 1 1 1 0\ntick 0 0 1 1 1 0\n")}
C_MAKERS = pytest.mark.parametrize("maker", ["jjp", "pb"])


def play(built, maker, tmp_path, cfg, script):
    d = tmp_path / "modes"
    d.mkdir(exist_ok=True)
    (d / "scorefeed.cfg").write_text(cfg)
    (tmp_path / "s.txt").write_text(script)
    p = subprocess.run([built[maker], str(d), str(tmp_path / "s.txt")], capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, p.stderr
    return p.stdout.replace("CARDS END\n", "."), p.stderr


HOLDS = "hold Scoop Dash\nhold Ramp Rush\nhold Another Mode\n"


def holds(scoop, ramp):
    say = {True: "it waits for its week", False: "may start"}
    return "HOLD Scoop Dash: %s\nHOLD Ramp Rush: %s\nHOLD Another Mode: may start\n" % (say[scoop], say[ramp])


@needs_gcc
@C_MAKERS
def test_the_week_turns_between_games_and_its_mode_alone_counts(built, league, tmp_path, maker):
    on, off = GAME[maker]
    out, log = play(built, maker, tmp_path, league.cfg, "".join((
        shift(), "sleep 1200\n", HOLDS, "cards\n",
        on, "result 1 5000 1 9000 Scoop Dash\nresult 1 8000 1 9000 Ramp Rush\n", off, "sleep 2500\ncards\n",
        on, shift(1), "sleep 1200\n", HOLDS, "result 1 6500 1 9000 Scoop Dash\n", off, "sleep 2500\n", HOLDS, "cards\n",
        on, "result 1 1234 1 9000 Ramp Rush\n", off, "sleep 2500\ncards\n")))
    assert out == "".join((
        holds(False, True), "CARD|THIS WEEK: SCOOP DASH|NO SCORE YET\n.", "CARD|THIS WEEK: SCOOP DASH|SHOP  5,000\n.",
        holds(False, True), holds(True, False),
        "CARD|THIS WEEK: RAMP RUSH|NO SCORE YET|LAST WEEK'S WINNER|SHOP  6,500\n.",
        "CARD|THIS WEEK: RAMP RUSH|SHOP  1,234|LAST WEEK'S WINNER|SHOP  6,500\n.")), log
    assert [(st, p["week"], p["mode"], p["results"][0]["points"]) for st, p in league.posts] == [
        (200, WEEK, "Scoop Dash", 5000), (200, WEEK, "Scoop Dash", 6500), (200, WEEK + 1, "Ramp Rush", 1234)]
    assert "weekly challenge: week %d has Scoop Dash (turn 1 of 2)" % WEEK in log and league.key not in log
    # the machine again, with the server off: the card is the one it kept
    league.close()
    out, log = play(built, maker, tmp_path, league.cfg, shift(1) + "sleep 1200\ncards\n")
    assert out == "CARD|THIS WEEK: RAMP RUSH|SHOP  1,234|LAST WEEK'S WINNER|SHOP  6,500\n."
    assert log.count("gave no scores") == 1 and "last week's winner is SHOP with 6500" in log


@needs_gcc
@C_MAKERS
def test_a_wrong_clock_goes_by_the_servers(built, league, tmp_path, maker):
    out, log = play(built, maker, tmp_path, league.cfg, shift(-20) + "sleep 2500\n" + HOLDS)
    assert out == holds(False, True) and "off the server's - the week goes by the server's" in log
    out, log = play(built, maker, tmp_path, league.cfg, "unset\nsleep 2500\n" + HOLDS)
    assert out == holds(False, True) and "clock was never set" in log
    league.close()
    out, log = play(built, maker, tmp_path, league.cfg, "unset\nsleep 1200\n" + HOLDS + "cards\n")
    assert out == holds(False, False) + "."


@needs_gcc
@C_MAKERS
def test_the_week_never_turns_under_an_open_start_menu(built, league, tmp_path, maker):
    out, _log = play(built, maker, tmp_path, league.cfg,
                     shift() + "sleep 1200\nmenu 1\n" + shift(1) + "sleep 1200\n" + HOLDS + "menu 0\nsleep 1200\n" + HOLDS)
    assert out == holds(False, True) + holds(True, False)


@needs_gcc
@C_MAKERS
def test_lines_the_app_did_not_write_are_left_out(built, league, tmp_path, maker):
    cfg = league.cfg.replace("weekly ", "weekly x", 1) + "weekmode nonsense\n"
    _out, log = play(built, maker, tmp_path, cfg, "sleep 100\n")
    assert "a weekly line was left out" in log and "a weekmode line was left out" in log and "weekly challenge: on" not in log


def test_the_builds_follow_the_shared_week_code():
    from pinball_decryptor.plugins.jjp import custom_modes as JC
    assert "jjp_week.h" in [os.path.basename(p) for p in JC.runtime_sources()]
    sys.path.insert(0, os.path.join(ROOT, "tools", "padvm"))
    try:
        import build
        assert "jjp_week.h" in [os.path.basename(p) for p in build.sources("pbio")]
    finally:
        sys.path.remove(os.path.join(ROOT, "tools", "padvm"))


# ---- the P-ROC runtime: Spooky's Rick and Morty, American Pinball, Dutch Pinball ------------------------------------------
PROC = os.path.join(ROOT, "tools", "spooky_emu", "modes", "proc", "padmodes_proc.py")
PY27 = shutil.which("python2.7") or next(iter(glob.glob(
    "/var/tmp/pad_ap/mamba/pkgs/https/conda.anaconda.org/conda-forge/linux-64/python-2.7*/bin/python2.7")), None)
PROC_GAME = """
import sys, time, types
try:
    import ctypes
except ImportError:                     # a Python 2.7 copied without its libffi: only the video modes use it
    sys.modules["ctypes"] = types.ModuleType("ctypes")
if sys.version_info[0] == 2:
    import imp
    pm = imp.load_source("pm", sys.argv[1])
else:
    import importlib.util as u
    spec = u.spec_from_file_location("pm", sys.argv[1])
    pm = u.module_from_spec(spec)
    spec.loader.exec_module(pm)
real, off = time.time, [0.0]
pm.time = types.ModuleType("time")
for n in dir(time):
    setattr(pm.time, n, getattr(time, n))
pm.time.time = lambda: real() + off[0]
pm.Weeks.POLL, pm.Weeks.LOOK = 0.05, 0.1
b = None

def arm():
    global b
    if b is None:
        b = pm.make_boards(sys.argv[2])
        time.sleep(0.6)

for ln in open(sys.argv[3]):
    w = ln.split()
    if w[0] == "shift":
        off[0] = float(w[1])
    elif w[0] == "unset":
        off[0] = 86400.0 * 365 - real()
    else:
        arm()
        if w[0] == "wait":
            time.sleep(float(w[1]))
        elif w[0] == "menu":
            pm.PRACTICE["open"] = w[1] == "1"
        elif w[0] == "start":
            b.game_start(0, 0)
        elif w[0] == "run":
            b.result(ln.split(None, 2)[2].strip(), 1, int(w[1]), True, 9.7, None)
        elif w[0] == "end":
            b.game_end([9000], 1, False)
        elif w[0] == "hold":
            print("hold %s: %s" % (ln[5:].strip(), pm.week_hold(ln[5:].strip())))
        elif w[0] == "cards":
            print("cards " + " // ".join(" / ".join(b.weeks.card(i["week"])) for i in b.weeks.items()))
    sys.stdout.flush()
time.sleep(0.3)
"""


@pytest.fixture(params=["3", "2.7"])
def proc(request, tmp_path, league):
    exe = sys.executable if request.param == "3" else PY27
    if exe is None:
        pytest.skip("no Python 2.7, the games' own, here")
    d = tmp_path / "game" / "pad" / "modes"
    d.mkdir(parents=True)
    (tmp_path / "t.py").write_text(PROC_GAME)
    log = tmp_path / "l.log"

    def play(steps, cfg=None):
        (d / "scorefeed.cfg").write_text(league.cfg if cfg is None else cfg)
        (tmp_path / "steps").write_text(steps)
        log.write_text("")
        p = subprocess.run([exe, str(tmp_path / "t.py"), PROC, str(d), str(tmp_path / "steps")], capture_output=True, text=True,
                           timeout=60, env=dict(os.environ, PAD_MODES_LOG=str(log), PYTHONDONTWRITEBYTECODE="1"))
        assert p.returncode == 0, p.stderr
        assert league.key not in log.read_text() + p.stdout and "Traceback" not in log.read_text(), log.read_text()
        return log.read_text() + p.stdout
    return play


def test_proc_the_week_counts_and_turns_between_games(proc, league):
    out = proc(shift() + "hold Scoop Dash\nhold Ramp Rush\nhold Other\ncards\n"
               "start\nrun 5000 Scoop Dash\nrun 9000 Ramp Rush\nend\nwait 1.5\ncards\n")
    assert "week %d has Scoop Dash (turn 1 of 2)" % WEEK in out
    assert "hold Scoop Dash: None" in out and "hold Ramp Rush: it waits for its week" in out and "hold Other: None" in out
    assert "cards THIS WEEK: SCOOP DASH / NO SCORE YET" in out
    [(status, post)] = league.posts
    assert status == 200 and post["week"] == WEEK and post["mode"] == "Scoop Dash" and post["rules"] == "a" * 16
    assert "cards THIS WEEK: SCOOP DASH / SHOP  5,000" in out
    # Monday comes in the middle of a game: that game is still last week's, and the next one is the new week's
    league.off += 86400
    out = proc(shift() + "start\nshift %d\nwait 0.5\nhold Ramp Rush\nrun 7000 Scoop Dash\nend\nwait 2\nhold Scoop Dash\n"
               "hold Ramp Rush\ncards\n" % round(SUN - time.time() + 86400))
    assert out.count("hold Ramp Rush: it waits for its week") == 1 and "hold Ramp Rush: None" in out
    assert "week %d has Ramp Rush (turn 2 of 2)" % (WEEK + 1) in out and "hold Scoop Dash: it waits for its week" in out
    assert league.posts[1][0] == 200 and league.posts[1][1]["week"] == WEEK
    assert "THIS WEEK: RAMP RUSH / NO SCORE YET / LAST WEEK'S WINNER / SHOP  " in out


def test_proc_the_clock_the_menu_and_the_server_gone(proc, league):
    out = proc("unset\nwait 0.5\nhold Ramp Rush\n")               # the server's time puts a clock never set right
    assert "the week goes by the server's" in out and "hold Ramp Rush: it waits for its week" in out
    out = proc(shift() + "menu 1\nshift %d\nwait 0.6\nhold Ramp Rush\nmenu 0\nwait 0.6\nhold Ramp Rush\n" % round(
        SUN - time.time() + 86400))
    assert out.index("hold Ramp Rush: it waits for its week") < out.index("hold Ramp Rush: None")
    league.close()
    out = proc("unset\nhold Ramp Rush\ncards\nstart\nrun 5000 Scoop Dash\nend\nwait %s\n" % (3 if os.name == "nt" else 0.3))      # Windows refuses a closed port after 2 s
    assert "the machine's clock was never set" in out and "hold Ramp Rush: None" in out and "best run of" not in out
    assert "gave no scores - it did not answer" in out


def test_proc_kept_scores_bad_lines_and_a_mode_not_here(proc, league):
    proc(shift() + "start\nrun 5000 Scoop Dash\nend\nwait 1.5\n")
    league.close()
    assert "cards THIS WEEK: SCOOP DASH / SHOP  5,000" in proc(shift() + "cards\n")       # with the server off, from the file
    cfg = "".join(ln + "\n" for ln in league.cfg.splitlines() if not (ln.startswith("weekmode ") and "Scoop Dash" in ln))
    out = proc(shift() + "hold Ramp Rush\ncards\n", cfg + "weekly zz|1|2\nweekmode %s|7|%s|X\n" % (league.id, "a" * 16))
    assert "has a mode this machine does not have" in out and "THIS WEEK: SCOOP DASH / SHOP" in out
    assert "a weekly line was left out - its board is not on the line before" in out
    assert "a weekmode line was left out - the line is not one the app writes" in out


# ---- the same story on Godot (Looney Tunes, Barrels of Fun) and Unity (six Spooky titles) --------------------------------
GD_DRIVER = """
    extends Node
    func _ready():
        var P = get_node("/root/PadModes")
        for a in OS.get_cmdline_user_args():
            var w = a.get_slice("=", 0)
            var v = a.substr(w.length() + 1)
            if w == "shift":
                P.wk_test_off = v.to_int()
            elif w == "unset":
                P.wk_test_off = 86400 * 365 - int(Time.get_unix_time_from_system())
            elif w == "wait":
                await get_tree().create_timer(v.to_float()).timeout
            elif w == "menu":
                P.set_process(true)
                P.pr_open = v == "1"
            elif w == "start":
                Game.players = [Game.new_player()]
                P._board_game_start()
            elif w == "run":
                Game.players[0].data.score = 9000
                P._board_result({"name": v.get_slice(",", 1), "total": v.to_int(), "run_player": 0, "started_at": 0.0}, true)
            elif w == "end":
                P._board_game_end()
                Game.players = []
            elif w == "hold":
                print("hold %s: %s" % [v, P.wk_hold(v) if P.wk_hold(v) != "" else "None"])
            elif w == "cards":
                for b in P.wk_boards:
                    print("cards " + " / ".join(P.wk_card(b)))
        get_tree().quit()
"""
CS_MAIN = r"""
static class Main_ {
    static void Main(string[] a) {
        long off = 0;
        Boards.LookMs = 100; Boards.KeepIn = a[0];
        Boards.Clock = () => DateTime.UtcNow.AddSeconds(off);
        bool menu = false;
        Boards.MenuOpen = () => menu;
        foreach (string s in a.Skip(1)) {
            string w = s.Split('=')[0], v = s.Contains("=") ? s.Substring(w.Length + 1) : "";
            if (w == "shift") { off = long.Parse(v); continue; }
            if (w == "unset") { off = 86400L * 365 - (long)(DateTime.UtcNow - new DateTime(1970, 1, 1)).TotalSeconds; continue; }
            if (Boards.On == null) Boards.Make(a[0]);
            if (w == "wait") System.Threading.Thread.Sleep((int)(1000 * double.Parse(v, CultureInfo.InvariantCulture)));
            if (w == "menu") menu = v == "1";
            if (w == "start") Boards.On.GameStart();
            if (w == "run") { Glue.S = 9000; Boards.On.Result(new CMode { Name = v.Split(',')[1], Total = long.Parse(v.Split(',')[0]) }, true); }
            if (w == "end") Boards.On.GameEnd();
            if (w == "hold") Console.WriteLine("hold " + v + ": " + (Boards.Hold(v) ?? "None"));
            if (w == "cards") for (int k = 0; k < Boards.Cards; k++) Console.WriteLine("cards " + string.Join(" / ", Boards.Card(k)));
        }
    }
}
"""


@pytest.fixture(params=["godot", "unity"])
def runtime(request, tmp_path, monkeypatch, league):
    import test_pad2293_mode_boards_spooky as O
    if request.param == "unity":
        if not (sys.platform.startswith("linux") and shutil.which("mcs") and shutil.which("mono")):
            pytest.skip("no mcs and mono here (apt install mono-mcs mono-runtime)")
        with open(O.UNITY, encoding="utf-8") as f:
            src = f.read()
        parts = [re.search(r"^public class %s \{.*?^\}" % n, src, re.M | re.S).group(0) for n in ("Feed", "Boards")]
        (tmp_path / "t.cs").write_text(O.STANDIN[:O.STANDIN.index("static class Main_")] + CS_MAIN + "\n".join(parts))
        got = subprocess.run(["mcs", "-nologo", "-out:" + str(tmp_path / "t.exe"), str(tmp_path / "t.cs")],
                             capture_output=True, text=True)
        assert got.returncode == 0, got.stdout + got.stderr

        def run(cfg, steps):
            (tmp_path / "scorefeed.cfg").write_text(cfg)
            r = subprocess.run(["mono", str(tmp_path / "t.exe"), str(tmp_path)] + steps, capture_output=True, text=True, timeout=60)
            assert r.returncode == 0, r.stderr
            return r.stdout
    else:
        exe = O.G._godot() if sys.platform.startswith("linux") else None
        if exe is None:
            pytest.skip("no Godot 4 on this Linux (PAD_GODOT, or godot on PATH)")
        name = "pad2629_t_%d" % os.getpid()

        def run(cfg, steps):
            root = tmp_path / ("g%d" % len(list(tmp_path.glob("g*"))))
            root.mkdir()
            monkeypatch.setattr(O.G, "DRIVER", GD_DRIVER)
            monkeypatch.setattr(O.G, "TITLE", "")
            monkeypatch.setattr(O.G, "MODES", {"scorefeed.cfg": cfg})
            O.G._project(str(root), name)
            [gd] = glob.glob(str(root) + "/**/pad_modes.gd", recursive=True)
            with open(gd, encoding="utf-8") as f:
                src = f.read()
            for a, b in (("const WK_LOOK_MS := 2000", "var wk_test_off := 0\nconst WK_LOOK_MS := 100"),
                         ("\treturn int(Time.get_unix_time_from_system())\n",
                          "\treturn int(Time.get_unix_time_from_system()) + wk_test_off\n"),
                         ('var wk_file := "user://pad_weekly.txt"', 'var wk_file := "%s/kept.txt"' % tmp_path)):
                assert src.count(a) == 1, a
                src = src.replace(a, b)
            with open(gd, "w", encoding="utf-8", newline="\n") as f:
                f.write(src)
            play, path = exe
            r = play({"PAD_MODES_LOG": "/dev/null"}, ["--headless", "--path", path(str(root)), "--"] + steps)
            out = r.stdout + r.stderr
            assert r.returncode == 0 and "SCRIPT ERROR" not in out and "Parse Error" not in out, out
            return out

    def play_steps(*steps, cfg=None):
        out = run(league.cfg if cfg is None else cfg, list(steps))
        assert league.key not in out
        return out
    return play_steps


def _at(days=0):
    return "shift=%d" % round(SUN - time.time() + days * 86400)


def test_spooky_the_week_counts_and_turns_between_games(runtime, league):
    out = runtime(_at(), "wait=1.5", "hold=Scoop Dash", "hold=Ramp Rush", "hold=Other", "cards", "start", "run=5000,Scoop Dash",
                  "run=9000,Ramp Rush", "end", "wait=2", "cards")
    assert "week %d has Scoop Dash (turn 1 of 2)" % WEEK in out, out
    assert "hold Scoop Dash: None" in out and "hold Ramp Rush: it waits for its week" in out and "hold Other: None" in out
    assert "cards THIS WEEK: SCOOP DASH / NO SCORE YET" in out
    [(status, post)] = league.posts
    assert status == 200 and post["week"] == WEEK and post["mode"] == "Scoop Dash" and post["rules"] == "a" * 16
    assert "cards THIS WEEK: SCOOP DASH / SHOP  5,000" in out
    league.off += 86400
    out = runtime(_at(), "wait=0.7", "start", _at(1), "wait=0.7", "hold=Ramp Rush", "run=7000,Scoop Dash", "end", "wait=2.5",
                  "hold=Scoop Dash", "hold=Ramp Rush", "cards")
    assert out.count("hold Ramp Rush: it waits for its week") == 1 and "hold Ramp Rush: None" in out, out
    assert "week %d has Ramp Rush (turn 2 of 2)" % (WEEK + 1) in out and "hold Scoop Dash: it waits for its week" in out
    assert league.posts[1][0] == 200 and league.posts[1][1]["week"] == WEEK
    assert "THIS WEEK: RAMP RUSH / NO SCORE YET / LAST WEEK'S WINNER / SHOP  7,000" in out


def test_spooky_clock_menu_kept_scores_and_bad_lines(runtime, league):
    out = runtime("unset", "wait=2", "hold=Ramp Rush", "start", "run=5000,Scoop Dash", "end", "wait=1.5")
    assert "the week goes by the server's" in out and "hold Ramp Rush: it waits for its week" in out, out
    out = runtime(_at(), "wait=0.7", "menu=1", _at(1), "wait=0.7", "hold=Ramp Rush", "menu=0", "wait=0.7", "hold=Ramp Rush")
    assert out.index("hold Ramp Rush: it waits for its week") < out.index("hold Ramp Rush: None"), out
    league.close()
    assert "cards THIS WEEK: SCOOP DASH / SHOP  5,000" in runtime(_at(), "wait=0.7", "cards")     # from the file
    out = runtime("unset", "wait=0.7", "hold=Ramp Rush", "cards", "start", "run=5000,Scoop Dash", "end")
    assert "the machine's clock was never set" in out and "hold Ramp Rush: None" in out and "best run of" not in out, out
    assert "gave no scores - it did not answer" in out
    cfg = "".join(ln + "\n" for ln in league.cfg.splitlines() if not (ln.startswith("weekmode ") and "Scoop Dash" in ln))
    out = runtime(_at(), "wait=0.7", "cards", cfg=cfg + "weekly zz|1|2\nweekmode %s|7|%s|X\n" % (league.id, "a" * 16))
    assert "has a mode this machine does not have" in out and "THIS WEEK: SCOOP DASH / SHOP" in out, out
    assert "a weekly line was left out - its board is not on the line before" in out
    assert "a weekmode line was left out - the line is not one the app writes" in out


# ---- the app --------------------------------------------------------------------------------------------------------------
def test_a_rebuilt_card_has_the_weekly_lines_once(tmp_path, monkeypatch):
    from pinball_decryptor.plugins import mode_feed as MF
    joined = MB.join(None, MB.check_invite(MB.invite(MB.new_weekly_board("Friday league", ROWS, URL, SUNDAY), "Shop")))
    cfg = tmp_path / "scorefeed.cfg"
    (tmp_path / "boards.json").write_text("{}")
    for name, got in (("cfg_path", str(cfg)), ("boards_path", str(tmp_path / "boards.json")),
                      ("lights_path", str(tmp_path / "none.json")), ("board_lines", MB.cfg_lines(joined, ROWS, True))):
        monkeypatch.setattr(MF.ModeFolderFeed, name, lambda self, label, got=got: got)
    cfg.write_text("off\ntitle T 1.0\n")
    MF.refresh_boards({}, "T")
    once = cfg.read_text()
    assert [ln.split(" ")[0] for ln in once.splitlines()] == ["off", "title", "board", "weekly", "weekmode", "weekmode"]
    MF.refresh_boards({}, "T")
    assert cfg.read_text() == once


@pytest.mark.parametrize("engine,yes", [(None, True), ("proc", True), ("pinheck", False), ("padrules", False)])
def test_which_makers_machines_know_weeks(engine, yes):
    from types import SimpleNamespace
    from pinball_decryptor.plugins.mode_feed import ModeFolderFeed
    feed = ModeFolderFeed(lambda: SimpleNamespace(load_port=lambda label: {"engine": engine}), None)
    assert feed.knows_weeks("T") is yes


def test_spike_3_knows_weeks_when_its_start_menu_has_challenges(monkeypatch):
    from types import SimpleNamespace
    from pinball_decryptor.plugins.stern import mode_boards as SB
    monkeypatch.setattr("pinball_decryptor.plugins.stern.accessibility.is_spike3", lambda prof: prof.s3)
    assert SB.weekly_on(None) and SB.weekly_on(SimpleNamespace(s3=False))
    assert SB.weekly_on(SimpleNamespace(s3=True, challenge_menu=1, challenges=()))
    assert not SB.weekly_on(SimpleNamespace(s3=True, challenge_menu=0, challenges=()))


@pytest.mark.parametrize("name", sorted(os.path.basename(p) for p in glob.glob(
    os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "pb_modes", "ports", "*.json"))))
def test_pinball_brothers_card_can_show_with_no_attract_items(name, monkeypatch):
    """The week's card goes by the lines that say how long attract waits and which buttons end it."""
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    monkeypatch.syspath_prepend(os.path.join(root, "tools", "pb_modes"))
    import mkpbmodes as M
    with open(os.path.join(root, "tools", "pb_modes", "ports", name), encoding="utf-8") as f:
        port = json.load(f)
    assert M.attract_lines({}, port) == []
    lines = M.attract_lines({}, port, week=True)
    assert lines[0].startswith("attract_every ") and any(ln.startswith("abuttons ") for ln in lines)
    assert not any(ln.startswith("attract_item") for ln in lines)
