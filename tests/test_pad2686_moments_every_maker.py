"""PAD-2686: the moments on the TV and stream pages (PAD-2657) come from every maker's machines.  Each sender runs its own
code here for two games with the machine turned off between them: one that sets the champion, then a game of two in which the
lead changes and the champion is beaten.  A machine counts its games from 1 each time it is turned on."""
import json
import os
import re
import shutil
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_pad2101_jjp_score_feed as T_JJP  # noqa: E402
import test_pad2101_spooky_score_feed as T_PROC  # noqa: E402
import test_pad2467_names_godot as T_GD  # noqa: E402
import test_pad2467_names_unity as T_CS  # noqa: E402
import test_pad2575_spike1_score_feed as T_S1  # noqa: E402
from test_pad2633_mode_events import _ticks, c_feeds, proc  # noqa: E402, F401
from test_pad2657_live_moments import js, needs_node  # noqa: E402, F401

from pinball_decryptor.core import live_pages as LP, phone_page as PP  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
A = "192.168.1.31"
needs_gcc = T_JJP.needs_gcc
CFG = "title T\nport t 1\n"


def _sent(tmp_path, live, go):
    """What *go(folder)* posts, its folder holding a score feed's settings."""
    sink = T_JJP._Sink()
    try:
        (tmp_path / "scorefeed.cfg").write_text("feed %s\n%s%s" % (sink.url, CFG, "live\n" * live))
        go(tmp_path)
        return sink.json()
    finally:
        sink.close()


def _moments(first, second, live=True):
    """The two games on the pages: *first* and *second* are the posts of each time the machine was on."""
    clock = [1000.0]
    board, records = PP.ScoreBoard(clock=lambda: clock[0]), LP.Records()

    def hear(posts):
        for doc in posts:
            assert board.take(A, doc), doc
            records.heard(A, doc)
        view = records.view()
        return board.all()[0], [p["id"] for g in view["today"] for p in g["top"]], [c for c in view["champions"] if c["new"]]

    ends = [[d for d in posts if not d.get("event") and d.get("scores")] for posts in (first, second)]
    assert [len(e) for e in ends] == [1, 1]
    assert ends[0][0]["game_number"] == ends[1][0]["game_number"] == 1       # turned on again: it counts from 1
    assert len(ends[1][0]["scores"]) == 2
    m, rows, new = hear(first)
    assert (m["ended"], len(rows), new) == (0, 1, [])
    clock[0] += 600
    m, now, new = hear(second)
    assert m["ended"] == 0                                  # the stream page shows these final scores, not old ones
    assert len(now) == 3 and set(rows) < set(now)
    best = max(ends[1][0]["scores"])
    assert [(c["score"], c["player"], c["from"]) for c in new] == [(str(best), ends[1][0]["scores"].index(best) + 1, A)]
    if live:                                                # the one ahead changes while the game is on
        lead = [d["scores"][1] > d["scores"][0] for d in second if d.get("event") and len(d.get("scores") or ()) == 2
                and d["scores"][0] != d["scores"][1]]
        assert set(lead) == {False, True}


# ------------------------------------------------------------------------------------------------ the C feeds
def _c(exe, script):
    def go(d):
        (d / "s.txt").write_text(script)
        p = subprocess.run([exe, str(d), str(d / "s.txt")], capture_output=True, timeout=60)
        assert p.returncode == 0, p.stderr
    return go


@needs_gcc
def test_jjp(c_feeds, tmp_path):                                                            # noqa: F811
    _moments(_sent(tmp_path, True, _c(c_feeds["jjp"], "start\nball 1\nscore 1 500\nscorehook\nballend\nattract\n")),
             _sent(tmp_path, True, _c(c_feeds["jjp"], "start\nball 1\nplayers 2\nscore 1 700\nscorehook\nballend\nsleep 600\n"
                                      "ball 2\nscore 2 900\nscorehook\nballend\nattract\n")))


@needs_gcc
def test_pinball_brothers(c_feeds, tmp_path):                                               # noqa: F811
    one = ("tick 0 0 0 0 0 0\ntick 1 0 0 1 1 0\nscore 1 500\ntick 1 0 0 1 1 1\ntick 1 0 1 1 1 1\ntick 1 0 0 1 3 1\n"
           "tick 1 0 1 1 3 1\ntick 0 0 0 1 3 1\n")
    two = ("tick 0 0 0 0 0 0\ntick 1 0 0 1 1 0\nscore 1 700\ntick 1 0 0 1 1 1\nsleep 600\ntick 1 0 1 1 1 1\n"
           "tick 1 0 0 2 1 0\ntick 1 0 0 2 1 1\nscore 2 900\ntick 1 0 0 2 1 1\nsleep 600\ntick 1 0 1 2 1 1\n"
           "tick 1 0 0 2 3 1\ntick 1 0 1 2 3 1\ntick 0 0 0 2 3 1\n")
    _moments(_sent(tmp_path, True, _c(c_feeds["pb"], one)), _sent(tmp_path, True, _c(c_feeds["pb"], two)))


CGC = r"""
#include "../tools/cgc_emu/cgc_feed.c"
static struct seen now;
static void read_now(struct seen *g) { *g = now; }
static void look(int in, int players, int up, int ball, int a, int b, int ms)
{
    now.in_game = in; now.idle = !in; now.balls = 3; now.players = players; now.up = up; now.ball = ball; now.score[1] = a; now.score[2] = b;
    usleep(ms * 1000);
}
int main(int argc, char **argv)
{
    pthread_t th;
    snprintf(feed.title, sizeof feed.title, "T");
    if (argc < 3 || !feed_load(argv[1])) return 3;
    game_read = read_now; feed_score_get = cf_score; feed_player_up = cf_player_up; feed_num_players = cf_players;
    pthread_create(&th, NULL, watch, NULL);
    look(0, 0, 0, 0, 0, 0, 1500);
    if (*argv[2] == '1') {
        look(1, 1, 1, 1, 0, 0, 900); look(1, 1, 1, 1, 500, 0, 900); look(1, 1, 1, 3, 500, 0, 900);
    } else {
        look(1, 2, 1, 1, 0, 0, 900); look(1, 2, 1, 1, 700, 0, 900); look(1, 2, 2, 1, 700, 0, 900);
        look(1, 2, 2, 1, 700, 900, 900); look(1, 2, 1, 3, 700, 900, 900); look(1, 2, 2, 3, 700, 900, 900);
    }
    look(0, 0, 0, 0, 0, 0, 3500);
    return 0;
}
"""


@needs_gcc
def test_chicago_gaming(tmp_path):
    exe, c = str(tmp_path / "cgc"), os.path.join(ROOT, "tests", "_pad2686_cgc_%d.c" % os.getpid())
    try:
        with open(c, "w", encoding="utf-8") as f:
            f.write(CGC)
        subprocess.run(["gcc", "-O1", "-w", "-rdynamic", "-o", exe, c, "-lpthread", "-ldl", "-lm"], check=True)
    finally:
        os.remove(c)

    def game(n):
        return lambda d: subprocess.run([exe, str(d), n], check=True, capture_output=True, timeout=60)
    _moments(_sent(tmp_path, True, game("1")), _sent(tmp_path, True, game("2")))


# ------------------------------------------------------------------------------------------------ Stern Spike 1
@T_S1.on_linux
def test_spike_1_sends_only_finished_games(tmp_path):
    exe = str(tmp_path / "s1")
    subprocess.run(["gcc", "-O1", "-Wno-unused-function", "-DS1_SCORE32=0", "-I", T_S1.S1, "-o", exe,
                    os.path.join(ROOT, "tests", "s1_feed_harness.c"), "-lutil"], check=True)

    def game(scores):
        out = subprocess.run([exe, "plug", "t100", "s=" + scores, "over", "t100", "read"], check=True, capture_output=True,
                             text=True, timeout=60).stdout
        return [json.loads(re.search(r"\n(\{.*\})\n", out).group(1))]
    _moments(game("500"), game("700,900"), live=False)


# ------------------------------------------------------------------------------------------------ the Python games
def test_the_python_games(proc, tmp_path):                                                  # noqa: F811
    """American Pinball, Dutch Pinball and Spooky's P-ROC games."""
    def game(*scores):
        def go(d):
            assert proc.make_feed(str(d))
            g = T_PROC._Game()
            rt = proc._runtime_class(T_PROC._Mode)(g, [], {})
            rt.pad_modes, g.players = [], [T_PROC._P() for _ in scores]
            rt.pad_feed("game_start")
            for i, score in enumerate(scores):
                g.ball, g.current_player_index = 1, i
                rt.pad_feed("ball_start", i + 1, 1)
                g.players[i].score = score
                _ticks(rt, 0.7)
                rt.pad_feed("ball_end")
            rt.pad_feed("game_end")
            _ticks(rt, 1.0)
        return go
    _moments(_sent(tmp_path, True, game(500)), _sent(tmp_path, True, game(700, 900)))


# ------------------------------------------------------------------------------------------------ the Unity games
CS_MAIN = r"""
  public static void Main(string[] a) {
    Feed.Make(a[0]);
    Feed.On.GameStart();
    for (int p = 1; p < a.Length; p++) {
      Glue.P = p - 1; Glue.S = 0; Feed.On.BallStart(p, 1, null); Wait(20);
      Glue.S = long.Parse(a[p]); Wait(900); Feed.On.BallEnd();
    }
    Feed.On.GameEnd(); Wait(1500);
  }
}
"""


def test_spookys_unity_games(tmp_path):
    if not shutil.which("mcs") or not shutil.which("mono"):
        pytest.skip("needs Mono's compiler (mcs) and mono")
    src = open(T_CS.CS, encoding="utf-8-sig").read().replace("\r\n", "\n")
    feed = src[src.index("public class Feed {"):src.index("// ------------------------------------------------------------------ mode boards")]
    stand = T_CS.STAND_IN
    stand = stand[:stand.index("  public static void Main(")] + CS_MAIN
    stand = stand.replace("return 100 * (P + 1);", "return S;").replace("public static int P;", "public static int P; public static long S;")
    (tmp_path / "t.cs").write_text(stand + feed, encoding="utf-8")
    exe = str(tmp_path / "t.exe")
    got = subprocess.run(["mcs", "-nologo", "-out:" + exe, str(tmp_path / "t.cs")], capture_output=True, text=True)
    assert got.returncode == 0, got.stdout + got.stderr
    _moments(_sent(tmp_path, True, lambda d: T_CS._run(exe, str(d), "500")),
             _sent(tmp_path, True, lambda d: T_CS._run(exe, str(d), "700", "900")))


# ------------------------------------------------------------------------------------------------ the Godot games
GD_READY = '''func _ready() -> void:
	await wait(1.0)
	_feed_join()
	for s in SCORES: _Game.players.append(FakePlayer.new())
	_Ev.game_started.emit()
	for i in SCORES.size():
		_Game.current_player_index = i
		_Ev.ball_started.emit()
		_Game.players[i].data["score"] = SCORES[i]
		await wait(0.9)
	_Ev.game_ended.emit()
	await wait(1.5)
	get_tree().quit()
'''


@pytest.mark.skipif(not T_GD._godot() and not os.environ.get("PAD_GODOT"), reason="Godot is not installed here")
def test_the_godot_games(tmp_path):
    """Barrels of Fun and Spooky's Looney Tunes."""
    code = T_GD._section("# ------------------------------------------------------------------ the score feed",
                         "# ------------------------------------------------------------------ PAD-2137")
    code += "".join(T_GD._func(f) for f in ("font", "colour", "_screen", "_style", "_fit"))
    main = T_GD.HARNESS % {"code": code}
    main = main[:main.index("func _ready() -> void:\n\tfor bad")]
    (tmp_path / "main.tscn").write_text('[gd_scene load_steps=2 format=3]\n[ext_resource type="Script" path="res://main.gd" '
                                        'id="1"]\n[node name="m" type="Node"]\nscript = ExtResource("1")\n')
    (tmp_path / "project.godot").write_text('config_version=5\n[application]\nconfig/name="t"\n'
                                            'run/main_scene="res://main.tscn"\n')

    def game(scores):
        def go(d):
            (d / "main.gd").write_text(main + "const SCORES = %s\n" % scores + GD_READY, encoding="utf-8")
            got = subprocess.run([os.environ.get("PAD_GODOT") or T_GD._godot(), "--path", str(d), "--audio-driver", "Dummy",
                                  "--headless"], capture_output=True, text=True, encoding="utf-8", timeout=90, cwd=str(d))
            out = got.stdout + got.stderr
            assert "SCRIPT ERROR" not in out and "Parse Error" not in out, out
        return go
    _moments(_sent(tmp_path, True, game([500])), _sent(tmp_path, True, game([700, 900])))


# ------------------------------------------------------------------------------------------------ the rules behind it
def _report(scores, number=1):
    return {"source": "PAD score feed", "game": "T", "game_number": number, "scores": scores}


def test_two_players_of_one_game_are_one_champion_and_a_later_game_ends_the_news():
    r = LP.Records()
    news = lambda: [c["score"] for c in r.view()["champions"] if c["new"]]                  # noqa: E731
    r.heard(A, _report([500, 900]))
    assert news() == []                                     # the first game of a title beats nobody
    kept = LP.Records(json.loads(json.dumps(r.keep())))     # the app was started again as well
    for r in (r, kept):
        r.heard(A, _report([950, 990]))
        assert news() == ["990"]
        r.heard(A, _report([950, 990]))                     # sent again
        assert news() == ["990"]
        r.heard(A, _report([100, 50]))                      # turned on again: another game 1, that beats nobody
        assert news() == []


def test_the_same_report_sent_again_does_not_bring_the_final_scores_back():
    clock = [0.0]
    b = PP.ScoreBoard(clock=lambda: clock[0])
    b.take(A, _report([500]))
    clock[0] = 100
    b.take(A, _report([500]))
    assert b.all()[0]["ended"] == 100
    b.take(A, _report([700]))
    assert b.all()[0]["ended"] == 0


@needs_node
def test_only_a_game_that_is_on_can_change_the_lead(js):                                    # noqa: F811
    assert js('''
const at = (playing, ...scores) => ({ playing, scores });
say([M.goesOn(undefined, ["5"]), M.goesOn(at(true, "5", "9"), ["18446744073709551615", "9"]), M.goesOn(at(true, "5"), ["5", "0"]),
     M.goesOn(at(true, "5", "9"), ["0", "0"]), M.goesOn(at(false, "5", "4"), ["7", "9"])]);
''') == [[False, True, True, False, False]]


def test_a_recorded_houdini_turned_on_twice():
    """What American Pinball's Houdini posted on the emulator (scripts/proof_pad2686_rig.sh)."""
    with open(os.path.join(ROOT, "tests", "data", "pad2686_houdini.json"), encoding="utf-8") as f:
        first, second = [[d for _t, d in posts] for posts in json.load(f)]
    _moments(first, second)
