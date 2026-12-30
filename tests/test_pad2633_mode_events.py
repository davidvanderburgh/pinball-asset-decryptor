"""PAD-2633: what each maker's machines really send for the TV and stream pages.  Every sender but Stern's (which had it)
runs its own code here and posts to a server; the posts go through the app's scoreboard.  Two things are held to: a score
made just after another is sent without waiting for a third, and the modes the user added start and end by name."""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import time

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_pad2101_jjp_score_feed as T_JJP  # noqa: E402
import test_pad2101_spooky_score_feed as T_PROC  # noqa: E402
import test_pad2120_pb_score_feed as T_PB  # noqa: E402
import test_pad2467_names_godot as T_GD  # noqa: E402
import test_pad2467_names_unity as T_CS  # noqa: E402

from pinball_decryptor.core import live_pages as LP, phone_page as PP  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
A = "192.168.1.31"
#: a name that must be escaped, and one beyond ASCII
QUOTED, UMLAUT = 'The "Big" One', "Zoë's Hunt"
needs_gcc = T_JJP.needs_gcc


def _page(posts):
    """What the page shows as modes after each post, repeats left out, and the last live scores."""
    board, records, seen = PP.ScoreBoard(), LP.Records(), [[]]
    for doc in posts:
        assert board.take(A, doc), doc
        records.heard(A, doc)
        modes = list(board.all()[0]["modes"])
        if modes != seen[-1]:
            seen.append(modes)
    return seen


def _modes(posts):
    return [(p["event"], p["mode"], p["kind"]) for p in posts if p.get("event") in ("mode_start", "mode_end")]


def _held(posts):
    """The live scores of player 1, in order."""
    return [p["scores"][0] for p in posts if p.get("event") == "score"]


def _story(posts):
    """The story every sender is told below: two modes, one left running at the game's end, and two quick scores."""
    assert _held(posts) == [500, 800]
    assert _modes(posts) == [("mode_start", QUOTED, "card"), ("mode_start", UMLAUT, "card"), ("mode_end", QUOTED, "card"),
                             ("mode_end", UMLAUT, "card")]
    assert _page(posts) == [[], [QUOTED], [QUOTED, UMLAUT], [UMLAUT], []]
    events = [p.get("event") for p in posts]
    assert events[-3:] == ["mode_end", "game_end", None]
    assert [p["seq"] for p in posts if "event" in p] == list(range(posts[0]["seq"], posts[0]["seq"] + len(posts) - 1))
    assert all("mode" not in p and "kind" not in p for p in posts if not (p.get("event") or "").startswith("mode_"))
    assert all(list(p)[-2:] == ["mode", "kind"] for p in posts if (p.get("event") or "").startswith("mode_"))


# ------------------------------------------------------------------------------------------------ the C feeds
@pytest.fixture(scope="module")
def c_feeds(tmp_path_factory):
    d, out = tmp_path_factory.mktemp("c"), {}
    for name, src in (("jjp", T_JJP.HARNESS), ("pb", T_PB.HARNESS)):
        out[name] = str(d / name)
        subprocess.run(["gcc", "-O1", "-Wall", "-Wextra", "-Wno-unused-function", "-Wno-unused-parameter", "-o",
                        out[name], src, "-lpthread"], check=True)
    return out


def _c_run(exe, tmp_path, script, live=True):
    sink = T_JJP._Sink()
    try:
        (tmp_path / "modes").mkdir()
        (tmp_path / "modes" / "scorefeed.cfg").write_text("feed %s\ntitle T\nport t 1\n%s" % (sink.url, "live\n" * live))
        (tmp_path / "s.txt").write_text(script, encoding="utf-8")
        p = subprocess.run([exe, str(tmp_path / "modes"), str(tmp_path / "s.txt")], capture_output=True, timeout=60)
        assert p.returncode == 0, p.stderr
        return sink.json()
    finally:
        sink.close()


@needs_gcc
def test_jjp(c_feeds, tmp_path):
    _story(_c_run(c_feeds["jjp"], tmp_path, "modes Not In A Game\nstart\nball 1\nscore 1 500\nscorehook\nscore 1 800\n"
                  "scorehook\nsleep 900\nmodes %s\nmodes %s|%s\nmodes %s\nmodes %s\nattract\n"
                  % (QUOTED, QUOTED, UMLAUT, UMLAUT, UMLAUT)))


@needs_gcc
def test_pinball_brothers(c_feeds, tmp_path):
    tick = "tick 1 0 0 1 1 1\n"
    _story(_c_run(c_feeds["pb"], tmp_path, "tick 0 0 0 0 0 0\nmodes Not In A Game\ntick 1 0 0 1 1 0\n" + tick +
                  "score 1 500\n" + tick + "score 1 800\n" + tick + "sleep 600\n" + tick +
                  "modes %s\nmodes %s|%s\nmodes %s\n" % (QUOTED, QUOTED, UMLAUT, UMLAUT) +
                  "tick 1 0 1 1 1 1\ntick 1 0 0 1 3 1\ntick 1 0 1 1 3 1\ntick 0 0 0 1 3 1\n"))


@needs_gcc
def test_without_live_events_no_mode_is_told(c_feeds, tmp_path):
    got = _c_run(c_feeds["jjp"], tmp_path, "start\nball 1\nscore 1 500\nmodes One\nattract\n", live=False)
    assert [p.get("event") for p in got] == [None]


@needs_gcc
def test_a_long_name_is_cut_between_letters_and_ends_as_it_started(c_feeds, tmp_path):
    long = "é" * 40
    got = _modes(_c_run(c_feeds["jjp"], tmp_path, "start\nball 1\nmodes %s\nmodes %s\nmodes\nattract\n" % (long, long)))
    assert got == [("mode_start", "é" * 31, "card"), ("mode_end", "é" * 31, "card")]


CGC = r"""
#include "../tools/cgc_emu/cgc_feed.c"
__attribute__((visibility("default"))) struct pad_votes pad_votes;
int main(int argc, char **argv)
{
    pthread_t th;
    if (argc < 3) return 2;
    snprintf(feed.title, sizeof feed.title, "T");
    if (!feed_load(argv[1])) return 3;
    feed.armed = 1;
    pthread_create(&th, NULL, feed_thread, NULL);
    feed.in_game = 1; feed.games = 1; feed.players = feed.player = 1;
    pad_votes.magic = argc > 3 ? 0x31565450u : PV_MAGIC;
    pad_votes.n = 2;
    pad_votes.name[0] = argv[2];
    pad_votes.name[1] = "Two";
    int on[] = {0, 1, 1, 2, 9, 0};
    for (unsigned i = 0; i < sizeof on / sizeof *on; i++) { pad_votes.active = on[i]; mode_look(1); }
    sleep(2);
    return 0;
}
"""


@needs_gcc
@pytest.mark.parametrize("old", [False, True])
def test_chicago_gamings_modes_come_from_the_modes_library(tmp_path, old):
    """The feed's library reads which mode runs out of the modes' own; one of an older make says nothing."""
    exe = str(tmp_path / "cgc")
    c = os.path.join(ROOT, "tests", "_pad2633_cgc_%d.c" % os.getpid())
    try:
        with open(c, "w", encoding="utf-8") as f:
            f.write(CGC)
        subprocess.run(["gcc", "-O1", "-w", "-rdynamic", "-o", exe, c, "-lpthread",
                        "-ldl", "-lm"], check=True)
    finally:
        os.remove(c)
    sink = T_JJP._Sink()
    try:
        (tmp_path / "scorefeed.cfg").write_text("feed %s\ntitle T\nlive\n" % sink.url)
        p = subprocess.run([exe, str(tmp_path), QUOTED] + ["old"] * old, capture_output=True, timeout=30)
        assert p.returncode == 0, p.stderr
        got = _modes(sink.json())
    finally:
        sink.close()
    assert got == ([] if old else [("mode_start", QUOTED, "card"), ("mode_end", QUOTED, "card"),
                                   ("mode_start", "Two", "card"), ("mode_end", "Two", "card")])


# ------------------------------------------------------------------------------------------------ the Python games
@pytest.fixture
def proc(tmp_path, monkeypatch):
    monkeypatch.setenv("PAD_MODES_LOG", str(tmp_path / "padmodes.log"))
    return T_PROC._load("pad_padmodes_proc_t2633", os.path.join(T_PROC.MODES, "proc", "padmodes_proc.py"))


def _mode(name, **more):
    return dict({"name": name, "file": name, "running": False, "carried": False, "cfg": {}}, **more)


def _proc_story(rt, g, sink):
    one, two, kept = _mode(QUOTED), _mode(UMLAUT), _mode("Kept", running=True, carried=True)
    rt.pad_modes = [one, two, kept]
    tick = lambda secs=0.0: _ticks(rt, secs)
    g.players = [T_PROC._P()]
    rt.pad_feed("game_start")
    g.ball = 1
    rt.pad_feed("ball_start", 1, 1)
    g.players[0].score = 500
    tick()
    g.players[0].score = 800
    tick(0.9)
    one["running"] = True
    tick()
    two["running"] = True
    tick()
    one["running"] = False
    tick()
    rt.pad_feed("game_end")
    assert T_PROC._wait(lambda: any("event" not in b for b in sink.json()))
    _story(sink.json())


def _ticks(rt, secs):
    end = time.time() + secs
    while True:
        rt.pad_feed("tick")
        if time.time() >= end:
            return
        time.sleep(0.02)


def test_the_python_games(proc, tmp_path):
    """Spooky's P-ROC games and American Pinball."""
    sink = T_PROC._Sink()
    try:
        assert proc.make_feed(T_PROC._cfg(tmp_path, "feed %s\ntitle T\nlive\n" % sink.url))
        g = T_PROC._Game()
        _proc_story(proc._runtime_class(T_PROC._Mode)(g, [], {}), g, sink)
    finally:
        sink.close()


def test_dutch_pinball_uses_the_same_feed():
    src = open(os.path.join(ROOT, "tools", "proc_modes", "padmodes_dp.py"), encoding="utf-8").read()
    assert "class DpRuntime(pm._runtime_class(_base())):" in src
    body = src.split("class DpRuntime(")[1].split("\nclass ")[0]
    assert "def pad_feed(" not in body


def test_a_practice_game_ends_on_the_page_and_is_not_reported(proc, tmp_path):
    sink = T_PROC._Sink()
    try:
        fd = proc.make_feed(T_PROC._cfg(tmp_path, "feed %s\ntitle T\nlive\n" % sink.url))
        fd.game_start()
        fd.ball_start(1, 1, [0, 0, 0, 0], 1)
        fd.modes(["One"])
        proc.PRACTICE["game"] = object()
        fd.game_end([5, 0, 0, 0], 1)
        assert T_PROC._wait(lambda: any(b.get("event") == "game_end" for b in sink.json()))
        time.sleep(0.3)
        assert [b.get("event") for b in sink.json()][-2:] == ["mode_end", "game_end"]
    finally:
        proc.PRACTICE["game"] = None
        sink.close()


# ------------------------------------------------------------------------------------------------ the Unity games
CS_MAIN = r"""
  public static void Main(string[] a) {
    Feed.Make(a[0]);
    Feed.On.Modes(new[] { "Not In A Game" });
    Feed.On.GameStart(); Feed.On.BallStart(1, 1, null);
    Glue.S = 500; Wait(20);
    Glue.S = 800; Wait(900); Feed.On.Modes(new[] { a[1] });
    Feed.On.Modes(new[] { a[1], a[2] }); Feed.On.Modes(new[] { a[2] }); Feed.On.Modes(new[] { a[2] });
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
    got = subprocess.run(["mcs", "-nologo", "-out:" + str(tmp_path / "t.exe"), str(tmp_path / "t.cs")],
                         capture_output=True, text=True)
    assert got.returncode == 0, got.stdout + got.stderr
    sink = T_JJP._Sink()
    try:
        (tmp_path / "scorefeed.cfg").write_text("feed %s\ntitle T\nlive\n" % sink.url)
        T_CS._run(str(tmp_path / "t.exe"), str(tmp_path), QUOTED, UMLAUT)
        _story(sink.json())
    finally:
        sink.close()


def test_the_unity_runtime_tells_the_feed_every_tick():
    src = open(T_CS.CS, encoding="utf-8-sig").read()
    assert "Feed.On.Modes(All.Where(m => m.Running && !m.Carried).Select(m => m.Name))" in src


# ------------------------------------------------------------------------------------------------ the Godot games
GD_READY = '''func _ready() -> void:
	await wait(1.0)
	_feed_join()
	_feed_modes(["Not In A Game"])
	_Game.players.append(FakePlayer.new())
	_Ev.game_started.emit()
	_Ev.ball_started.emit()
	_Game.players[0].data["score"] = 500
	for i in 4: await get_tree().process_frame
	_Game.players[0].data["score"] = 800
	await wait(1.0)
	_feed_modes([ONE])
	_feed_modes([ONE, TWO])
	_feed_modes([TWO])
	_feed_modes([TWO])
	_Ev.game_ended.emit()
	await wait(1.5)
	get_tree().quit()
'''


@pytest.mark.skipif(not T_GD._godot() and not os.environ.get("PAD_GODOT"), reason="Godot is not installed here")
def test_the_godot_games(tmp_path):
    """Spooky's Looney Tunes and Barrels of Fun."""
    code = T_GD._section("# ------------------------------------------------------------------ the score feed",
                         "# ------------------------------------------------------------------ PAD-2137")
    code += "".join(T_GD._func(f) for f in ("font", "colour", "_screen", "_style", "_fit"))
    main = T_GD.HARNESS % {"code": code}
    main = main[:main.index("func _ready() -> void:\n\tfor bad")] + "const ONE = %s\nconst TWO = %s\n" % (
        json.dumps(QUOTED), json.dumps(UMLAUT, ensure_ascii=False)) + GD_READY
    (tmp_path / "main.gd").write_text(main, encoding="utf-8")
    (tmp_path / "main.tscn").write_text('[gd_scene load_steps=2 format=3]\n[ext_resource type="Script" path="res://main.gd" '
                                        'id="1"]\n[node name="m" type="Node"]\nscript = ExtResource("1")\n')
    (tmp_path / "project.godot").write_text('config_version=5\n[application]\nconfig/name="t"\n'
                                            'run/main_scene="res://main.tscn"\n')
    sink = T_JJP._Sink()
    try:
        (tmp_path / "scorefeed.cfg").write_text("feed %s\ntitle T\nlive\n" % sink.url)
        got = subprocess.run([os.environ.get("PAD_GODOT") or T_GD._godot(), "--path", str(tmp_path), "--audio-driver",
                              "Dummy", "--headless"], capture_output=True, text=True, encoding="utf-8", timeout=90,
                             cwd=str(tmp_path))
        out = got.stdout + got.stderr
        assert "SCRIPT ERROR" not in out and "Parse Error" not in out, out
        _story(sink.json())
    finally:
        sink.close()


def test_the_godot_runtime_tells_the_feed_every_tick():
    body = T_GD._func("_process")
    assert "_feed_modes(" in body and '"carried"' in body
