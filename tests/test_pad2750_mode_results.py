"""PAD-2750: every maker's machines say how each run of a mode went (`mode_result`: whose run, won or not, its points), as
Stern's do.  Each runtime's own code is run here and posts to a server; what it posts goes through the app's trophies."""
import os
import shutil
import subprocess
import sys
import time

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_pad2162_padrules as T_RULES  # noqa: E402
import test_pad2633_mode_events as E  # noqa: E402
import test_pad2669_spike1_live as T_S1  # noqa: E402
from test_pad2633_mode_events import QUOTED, UMLAUT, c_feeds, needs_gcc, proc  # noqa: E402,F401

from pinball_decryptor.core import trophies as T  # noqa: E402

T_JJP, T_PROC, T_CS, T_GD = E.T_JJP, E.T_PROC, E.T_CS, E.T_GD
#: player 2's won run of one mode, then player 1's lost run of another, with player 1 up all along
TOLD = [("mode_start", QUOTED, 1, None, None), ("mode_result", QUOTED, 2, True, 1500), ("mode_end", QUOTED, 1, None, None),
        ("mode_start", UMLAUT, 1, None, None), ("mode_result", UMLAUT, 1, False, 40), ("mode_end", UMLAUT, 1, None, None)]


def _told(posts):
    return [(p["event"], p["mode"], p["player"], p.get("won"), p.get("points")) for p in posts
            if (p.get("event") or "").startswith("mode_")]


def _trophies(posts, folder):
    """Who earns what from *posts*, with the names only on the finished game's report."""
    t = T.Trophies(str(folder / "trophies.json"), str(folder / "trophies"), list, time.time)
    for kind, rule in (("won", {"mode": QUOTED}), ("lost", {"mode": UMLAUT}),
                       ("ran", {"mode": UMLAUT, "won": False}), ("board", {"mode": QUOTED, "points": 1500})):
        one, why = t.put("", kind, dict(rule, kind="board" if kind == "board" else "mode"), "", False)
        assert one and not why
    got = []
    for doc in posts:
        got += t.heard("192.168.1.31", doc if doc.get("event") else dict(doc, names=["Ann", "Bob"]), ())
    names = {v["id"]: v["name"] for v in t.view()}
    return sorted((names[a["trophy"]], a["name"]) for a in got)


def _check(posts, folder):
    assert _told(posts) == TOLD
    for p in posts:
        if p.get("event") == "mode_result":
            assert list(p)[-4:] == ["mode", "kind", "won", "points"] and p["kind"] == "card" and p["players"] == 2
        elif p.get("event"):
            assert "won" not in p and "points" not in p
    seqs = [p["seq"] for p in posts if p.get("event") and "seq" in p]
    assert seqs == sorted(set(seqs))
    assert _trophies(posts, folder) == [("board", "Bob"), ("ran", "Ann"), ("won", "Bob")]


# ------------------------------------------------------------------------------------------------ the C feeds
def test_a_jjp_mode_lives_until_its_result_is_out():
    """Its total can still be on the screen after it stopped running: its end waits for mode_over, which tells the result."""
    with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "jjp_emu", "jjpmodes.c"), encoding="utf-8") as f:
        src = f.read()
    assert "if ((running(&pms[k]) || pms[k].running_seen) && !pms[k].carried) live_on[n_live++]" in src


@needs_gcc
def test_jjp(c_feeds, tmp_path):
    posts = E._c_run(c_feeds["jjp"], tmp_path, "result 1 9 1 5 Not In A Game\nstart\nplayers 2\nball 1\nscore 1 500\nscorehook\n"
                     "sleep 700\nmodes %s\nresult 2 1500 1 900 %s\nmodes\nmodes %s\nnocount 1 40 0 900 %s\nmodes\nattract\n"
                     "result 1 9 1 5 After It\n" % (QUOTED, QUOTED, UMLAUT, UMLAUT))
    _check(posts, tmp_path)


@needs_gcc
def test_jjp_tells_nothing_of_a_practice_game_or_without_live_events(c_feeds, tmp_path):
    script = "%sstart\nball 1\nmodes One\nresult 1 1500 1 900 One\nmodes\nattract\n"
    for name, first, live in (("p", "type practice\n", True), ("l", "", False)):
        (tmp_path / name).mkdir()
        posts = E._c_run(c_feeds["jjp"], tmp_path / name, script % first, live)
        assert not [p for p in posts if p.get("event") == "mode_result"]
        assert live == bool(_told(posts))


@needs_gcc
def test_a_long_name_is_the_same_in_all_three(c_feeds, tmp_path):
    long = "é" * 31                                         # the harness reads 63 bytes of it
    posts = E._c_run(c_feeds["jjp"], tmp_path, "start\nball 1\nmodes %s\nresult 1 5 1 9 %s\nmodes\nattract\n" % (long, long))
    assert [t[:2] for t in _told(posts)] == [(e, long) for e in ("mode_start", "mode_result", "mode_end")]


@needs_gcc
def test_pinball_brothers(c_feeds, tmp_path):
    tick = "tick 1 0 0 1 1 1\n"
    posts = E._c_run(c_feeds["pb"], tmp_path, "tick 0 0 0 0 0 0\ntick 1 0 0 2 1 0\n" + tick + "score 1 500\n" + tick + "sleep 600\n" + tick +
                     "modes %s\nresult 2 1500 1 900 %s\nmodes\nmodes %s\nresult 1 40 0 900 %s\nmodes\n" % (QUOTED, QUOTED, UMLAUT, UMLAUT) +
                     "tick 1 0 1 1 1 1\ntick 1 0 0 1 3 1\ntick 1 0 1 1 3 1\ntick 0 0 0 1 3 1\n")
    _check(posts, tmp_path)


@needs_gcc
def test_a_pb_mode_that_starts_with_the_ball_is_its_own_players(c_feeds, tmp_path):
    """The ball start waits half a second to be sure of itself; the mode's start waits with it."""
    mine = "tick 1 0 0 2 1 0\nmodes %s\n" % QUOTED
    posts = E._c_run(c_feeds["pb"], tmp_path, "tick 0 0 0 0 0 0\ntick 1 0 0 1 1 0\nsleep 600\ntick 1 0 0 1 1 0\ntick 1 0 1 1 1 0\n" +
                     mine + "sleep 600\n" + mine + mine)
    told = [(p["event"], p["player"]) for p in posts if p.get("event") in ("ball_start", "mode_start")]
    assert told == [("ball_start", 1), ("ball_start", 2), ("mode_start", 2)]


CGC_STEPS = r"""
    static const int run[2][3] = {{2, 1, 1500}, {1, 0, 40}};
    ran(0, 1, 1, 9); mode_look(0);                                      /* a run of a game before: not told */
    for (int k = 0; k < 2; k++) {
        pad_votes.active = k + 1; mode_look(1); mode_look(1);
        ran(k, run[k][0], run[k][1], run[k][2]); pad_votes.active = 0; mode_look(1); mode_look(1);
    }
"""


@needs_gcc
def test_chicago_gaming(tmp_path):
    """The feed's library reads each run out of the modes' library, which fills it from padrules.h."""
    src = E.CGC.replace("int main(", "static void ran(int i, int player, int won, long long points)\n"
                        "{ PR_ENDED(i, player - 1, won, points); }\nint main(", 1)
    a = src.index("    int on[]")
    src = (src[:a] + CGC_STEPS + src[src.index("    sleep(2);"):]).replace('= "Two"', "= argv[3]").replace(
        "argc > 3 ? 0x31565450u : PV_MAGIC", "PV_MAGIC").replace("feed.players = feed.player = 1", "feed.player = 1; feed.players = 2")
    c, exe = os.path.join(E.ROOT, "tests", "_pad2750_cgc_%d.c" % os.getpid()), str(tmp_path / "cgc")
    try:
        with open(c, "w", encoding="utf-8") as f:
            f.write(src)
        subprocess.run(["gcc", "-O1", "-w", "-rdynamic", "-o", exe, c, "-lpthread", "-ldl", "-lm"], check=True)
    finally:
        os.remove(c)
    sink = T_JJP._Sink()
    try:
        (tmp_path / "scorefeed.cfg").write_text("feed %s\ntitle T\nlive\n" % sink.url)
        assert subprocess.run([exe, str(tmp_path), QUOTED, UMLAUT], timeout=30).returncode == 0
        posts = sink.json()
    finally:
        sink.close()
    _check(posts + [{"source": "PAD score feed", "game": "T", "game_number": 1, "players": 2, "scores": [0, 0]}], tmp_path)


def test_the_two_chicago_gaming_libraries_share_one_shape():
    """`pad_votes` is read by name from another library: a new field is a new number."""
    src = open(os.path.join(E.ROOT, "pinball_decryptor", "plugins", "cgc", "padrules_votes.h"), encoding="utf-8").read()
    assert "PV_MAGIC 0x34565450u" in src and "end[PV_ENDS]" in src


# ------------------------------------------------------------------------------------------------ the rules engine
@needs_gcc
@pytest.mark.parametrize("steps, how", [
    ("sw 10\nt 1400\nsw 11\nt 1700\nsw 10\n", (1, 2750000)),            # its shots made
    ("t 16000\nt 21500\n", (0, 0)),                                     # the time ran out first
    ("sw 10\nt 1400\nbe\n", (0, 250000)),
    ("tilt\n", (0, 0)),
])
def test_the_rules_engine_says_whose_run_it_was(tmp_path, steps, how):
    out = T_RULES._run(tmp_path, T_RULES._compile(tmp_path, rush=T_RULES.RUSH),
                       "np 2\np 1\ngs\np 1\nbs\nt 1000\nsw 20\nsw 21\nt 1100\n" + steps + "p 0\nge\n")
    assert [ln for ln in out if ln.startswith("ended")] == ["ended 0 1 %d %d" % how]


# ------------------------------------------------------------------------------------------------ Spike 1
S1_GAME = ("plug", "t100", "ended=1 1 9 Not In A Game", "s=0,0", "start", "t100", "s=500,0", "t2100", "mode=" + QUOTED, "t100",
           "ended=2 1 1500 " + QUOTED, "mode=", "t200", "mode=" + UMLAUT, "t100", "ended=1 0 40 " + UMLAUT, "mode=", "t200", "over",
           "ended=1 1 9 After It", "t200", "read")
machine = T_S1.machine


@T_S1.on_linux
def test_spike_1(machine, tmp_path):
    out = T_S1.lines(machine(*S1_GAME))
    assert _told(out) == TOLD
    assert _trophies(out, tmp_path) == [("board", "Bob"), ("ran", "Ann"), ("won", "Bob")]


@T_S1.on_linux
def test_spike_1_a_run_that_ends_with_the_game(machine, tmp_path):
    """The report goes first and may overtake it: the run is still its player's."""
    out = T_S1.lines(machine("plug", "t100", "s=0,0", "start", "t100", "mode=" + QUOTED, "t100", "ended=2 1 1500 " + QUOTED, "over",
                             "t400", "read"))
    events = [d.get("event") for d in out]
    assert events.index("mode_result") < events.index("game_end")
    assert ("won", "Bob") in _trophies(out, tmp_path)


# ------------------------------------------------------------------------------------------------ the Python games
def test_the_python_games(proc, tmp_path):
    """Spooky's P-ROC games, American Pinball and Dutch Pinball: the runtime's own stop of a mode."""
    sink = T_PROC._Sink()
    try:
        fd = proc.make_feed(T_PROC._cfg(tmp_path, "feed %s\ntitle T\nlive\n" % sink.url))
        fd.result("Not In A Game", 1, 5, True)
        fd.game_start()
        fd.ball_start(1, 1, [500, 0, 0, 0], 2)
        for name, player, points, won in ((QUOTED, 2, 1500, True), (UMLAUT, 1, 40, False)):
            fd.modes([name]), fd.result(name, player, points, won), fd.modes([])
        fd.game_end([500, 0, 0, 0], 2)
        fd.result("After It", 1, 5, True)
        assert T_PROC._wait(lambda: any("event" not in b for b in sink.json()))
        _check(sink.json(), tmp_path)
    finally:
        sink.close()


def test_the_python_games_practice(proc, tmp_path):
    sink = T_PROC._Sink()
    try:
        fd = proc.make_feed(T_PROC._cfg(tmp_path, "feed %s\ntitle T\nlive\n" % sink.url))
        fd.game_start()
        fd.ball_start(1, 1, [0, 0, 0, 0], 1)
        proc.PRACTICE["game"] = object()
        fd.modes(["One"]), fd.result("One", 1, 5, True), fd.modes([])
        fd.game_end([5, 0, 0, 0], 1)
        assert T_PROC._wait(lambda: any(b.get("event") == "game_end" for b in sink.json()))
        assert not [b for b in sink.json() if b.get("event") == "mode_result"]
    finally:
        proc.PRACTICE["game"] = None
        sink.close()


@pytest.mark.parametrize("path, call, before", [
    ("proc/padmodes_proc.py", '_state["feed"].result(m["name"], m.get("run_player", 0) + 1, m["total"], won)', "self.pad_board(m, won)"),
    ("unity/PadModes.cs", "Feed.On.Result(", "Boards.On.Result("),
    ("godot/pad_modes.gd", "_feed_result(m, won)", "_board_result(m, won)"),
])
def test_a_modes_stop_tells_the_feed_board_or_not(path, call, before):
    src = open(os.path.join(E.ROOT, "tools", "spooky_emu", "modes", path), encoding="utf-8-sig").read()
    at = src.index(call)
    assert 0 < src.index(before, at) - at < 200


# ------------------------------------------------------------------------------------------------ the Unity games
CS_MAIN = r"""
  static void Run(string n, int p, long pts, bool won) {
    Feed.On.Modes(new[] { n }); Feed.On.Result(new CMode { Name = n, RunPlayer = p, Total = pts }, won); Feed.On.Modes(new string[0]);
  }
  public static void Main(string[] a) {
    Feed.Make(a[0]); Glue.P = 1;
    Feed.On.Result(new CMode { Name = "Not In A Game" }, true);
    Feed.On.GameStart(); Feed.On.BallStart(1, 1, null); Wait(1200);
    Run(a[1], 1, 1500, true); Run(a[2], 0, 40, false);
    if (a.Length > 3) { Practice.Game = a; Run("One", 0, 5, true); }
    Feed.On.GameEnd(); Feed.On.Result(new CMode { Name = "After It" }, true); Wait(1500);
  }
}
"""


@pytest.mark.parametrize("practice", [False, True])
def test_spookys_unity_games(tmp_path, practice):
    if not shutil.which("mcs") or not shutil.which("mono"):
        pytest.skip("needs Mono's compiler (mcs) and mono")
    src = open(T_CS.CS, encoding="utf-8-sig").read().replace("\r\n", "\n")
    feed = src[src.index("public class Feed {"):src.index("// ------------------------------------------------------------------ mode boards")]
    (tmp_path / "t.cs").write_text(T_CS.STAND_IN[:T_CS.STAND_IN.index("  public static void Main(")] + CS_MAIN + feed, encoding="utf-8")
    got = subprocess.run(["mcs", "-nologo", "-out:" + str(tmp_path / "t.exe"), str(tmp_path / "t.cs")], capture_output=True, text=True)
    assert got.returncode == 0, got.stdout + got.stderr
    sink = T_JJP._Sink()
    try:
        (tmp_path / "scorefeed.cfg").write_text("feed %s\ntitle T\nlive\n" % sink.url)
        T_CS._run(str(tmp_path / "t.exe"), str(tmp_path), QUOTED, UMLAUT, *["practice"] * practice)
        posts = sink.json()
    finally:
        sink.close()
    if practice:
        assert [t[0] for t in _told(posts)].count("mode_result") == 2 and "One" in [t[1] for t in _told(posts)]
    else:
        _check(posts, tmp_path)


# ------------------------------------------------------------------------------------------------ the Godot games
GD_READY = '''func run(n: String, p: int, pts: int, won: bool) -> void:
	_feed_modes([n])
	_feed_result({"name": n, "run_player": p, "total": pts}, won)
	_feed_modes([])
func _ready() -> void:
	await wait(1.0)
	_feed_join()
	_feed_result({"name": "Not In A Game", "run_player": 0, "total": 5}, true)
	_Game.players.append(FakePlayer.new())
	_Game.players.append(FakePlayer.new())
	_Ev.game_started.emit()
	_Ev.ball_started.emit()
	await wait(1.0)
	run(ONE, 1, 1500, true)
	run(TWO, 0, 40, false)
	_Ev.game_ended.emit()
	_feed_result({"name": "After It", "run_player": 0, "total": 5}, true)
	await wait(1.5)
	get_tree().quit()
'''


@pytest.mark.skipif(not T_GD._godot() and not os.environ.get("PAD_GODOT"), reason="Godot is not installed here")
def test_the_godot_games(tmp_path, monkeypatch):
    """Spooky's Looney Tunes and Barrels of Fun."""
    monkeypatch.setattr(E, "GD_READY", GD_READY)
    monkeypatch.setattr(E, "_story", lambda posts: _check(posts, tmp_path))
    E.test_the_godot_games(tmp_path)


# ------------------------------------------------------------------------------------------------ the page
def test_every_maker_with_a_live_feed_offers_the_same_trophies():
    from pinball_decryptor.webui import trophies_host
    assert not hasattr(T, "tells_won")
    assert "tells_won" not in open(trophies_host.__file__, encoding="utf-8").read()
    js = open(os.path.join(E.ROOT, "pinball_decryptor", "webui", "static", "js", "tabs", "trophies.js"), encoding="utf-8").read()
    assert "won: false" not in js and '{ value: "won", label: "Win it" }' in js
