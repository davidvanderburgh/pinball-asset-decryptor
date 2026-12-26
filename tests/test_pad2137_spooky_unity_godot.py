"""PAD-2137: co-op play, teams and online co-op counts on Spooky's Unity runtime (unity/PadModes.cs, built into
prebuilt/<title>/PadModes.dll) and its Godot runtime (godot/pad_modes.gd, Looney Tunes), as JJP's jjpmodes.c and
jjp_feed.c do them (tools/jjp_emu/mkjjpmodes.py parse_coop / coop_team / parse_online are the reference).

The source checks run everywhere.  The Godot stories run the real pad_modes.gd on Godot 4 headless with the
PAD-2130 test's stand-ins for the game (skipped where there is no Godot 4).  Both runtimes are proven on the Spooky
rig too (work/artifacts/PAD-2137/rig_unity_* and rig_godot_*).
"""
import importlib.util
import json
import os
import re
import shutil
import sys
import uuid

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UNITY = os.path.join(ROOT, "tools", "spooky_emu", "modes", "unity")
CS = os.path.join(UNITY, "PadModes.cs")
GD = os.path.join(ROOT, "tools", "spooky_emu", "modes", "godot", "pad_modes.gd")
GLUES = ("glue_scooby.cs", "glue_bj.cs", "glue_pc.cs", "glue_ed.cs")
TITLES = ("scooby_doo", "beetlejuice", "halloween_78", "ultraman", "texas_chainsaw", "evil_dead")


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def mj():
    return _load("pad_mkjjpmodes_t2137ug", os.path.join(ROOT, "tools", "jjp_emu", "mkjjpmodes.py"))


@pytest.fixture(scope="module")
def cs():
    with open(CS, encoding="utf-8") as f:
        return f.read().replace("\r\n", "\n")


@pytest.fixture(scope="module")
def gd():
    with open(GD, encoding="utf-8") as f:
        return f.read().replace("\r\n", "\n")


def _body(src, start, end):
    i = src.index(start)
    return src[i:src.index(end, i + len(start))]


# ------------------------------------------------------------------ Unity: the source
def test_unity_reads_the_keys(cs, mj):
    assert '{ "online", 8 }' in cs                       # repeatable, up to 8 a mode
    assert 'PadRuntime.Get(title, "coop", "")' in cs
    names = re.search(r"CoNames = \{ (.*?) \};", cs).group(1)
    assert tuple(x.strip().strip('"') for x in names.split(",")) == mj.COOP_NAMES
    assert 'Label = "Co-op Play"' in cs and mj.COOP_ROW[1] == "Co-op Play"
    assert mj.COOP_HEADING == "Co-op Play".upper()      # the page's title is the label in capitals
    pc = _body(cs, "public static bool ParseCoop(", "\n    }\n")
    assert '"on" || w == "yes" || w == "coop" || w == "co-op"' in pc and '"teams" || w == "team"' in pc
    assert 'if (CoOn) sb.Append("coop = " + CoKeys[Co]' in cs     # saved with the levels
    assert "PadLevels.HcOn || PadLevels.DfOn || PadLevels.CoOn" in cs
    assert 'new[] { "start", "shot", "won", "end" }' in cs or '{ "start", "shot", "won", "end" }' in cs
    assert '"^[A-Za-z0-9_.-]{1,23}$"' in cs and mj._ONLINE_COUNT.pattern.replace("\\-", "-") == "^[A-Za-z0-9_.-]{1,23}$"
    assert "only a shot line names a switch" in cs


def test_unity_sides_are_jjps(cs, mj):
    assert "public static int Side(int p) { return Game == 1 ? 1 : Game == 2 ? (p & 1) + 1 : p + 1; }" in cs

    def side(game, p0):
        return 1 if game == 1 else (p0 & 1) + 1 if game == 2 else p0 + 1
    for game in (1, 2):
        for p in range(1, 5):
            assert side(game, p - 1) == mj.coop_team(game, p)
    # per-player progress is the side's: start_score on the side's total, keyed by side
    assert "score = Coop.SideScore(player, score); player = Coop.Side(player);" in cs
    # a teams game puts each team's progress by and brings it back at its ball
    bs = _body(cs, "public static void BallStart(List<CMode> all)", "\n    }\n\n")
    for k in ("Hits", "RunsGame", "RanThisGame", "EndedAt", "Got"):
        assert k in bs


def test_unity_banner_result_and_records(cs):
    assert '"TEAM SCORE "' in cs and '"TEAM 1 "' in cs and '"  TEAM 2 "' in cs
    assert 'Show(Game == 1 ? "CO-OP PLAY" : "TEAM PLAY", val, "", 4f)' in cs
    assert '"CO-OP " + n + " PLAYERS"' in cs and '"NEW CO-OP RECORD"' in cs and ", 10f)" in cs
    assert '"A TIE"' in cs and '"TEAM 1 WINS"' in cs and '"TEAM 2 WINS"' in cs
    assert '"pad_coop.scores"' in cs and '"# PAD co-op records: players, best team score\\n"' in cs
    assert 'string tmp = recPath + ".new";' in cs and "rename(tmp, recPath)" in cs


def test_unity_game_type_and_online_json(cs):
    gt = _body(cs, "public static string GameType(", "\n    }\n")
    assert '"challenge"' in gt and 'coop == 1 && players >= 2 ? "cooperation"' in gt
    assert 'coop == 2 && players >= 2 ? "team" : "standard"' in gt
    oj = _body(cs, "string OnlineJson(string o)", "\n    }\n")
    order = [oj.index(x) for x in ('\\"campaign\\":', '\\"team\\":', '\\"machine\\":', '\\"key\\":', '\\"counts\\":{')]
    assert order == sorted(order)
    assert 'if (campaign.Length == 0 && counts.Count == 0) return o;' in oj and 'Append("}}")' in oj
    # online co-op's config lines and the count's limits
    for k in ('"online "', '"team "', '"machine "', '"key "'):
        assert "ln.StartsWith(%s, StringComparison.Ordinal)" % k in cs
    assert "public const int CountsMax = 8;" in cs and "this game has 8 counts already" in cs
    # the modes' end counts land in the report: the feed's game end after the modes stop
    ge = _body(cs, "public void OnGameEnd()", "\n    }\n")
    assert ge.index("EndModes();") < ge.index("Feed.On.GameEnd()") < ge.index("Coop.GameEnd()")
    assert 'foreach (var m in All) Stop(m, "the game ended");' in _body(cs, "    void EndModes() {", "\n    }\n")


def test_unity_won_rule(cs):
    st = _body(cs, "    internal void Stop(CMode m, string why)", "\n    }\n")
    assert '(why == null && m.Complete > 0 && m.Made >= m.Complete) || why == "won"' in st
    assert 'why.StartsWith("end shot", StringComparison.Ordinal)' in st
    assert '(why == "time ran out" && m.EndShots.Count == 0 && m.Complete <= 0)' in st
    assert st.index("Coop.Online(m, 2, -1)") < st.index("Coop.Online(m, 3, -1)")


def test_every_glue_counts_the_players():
    for g in GLUES:
        with open(os.path.join(UNITY, g), encoding="utf-8") as f:
            assert "public static int NumPlayers()" in f.read(), g


@pytest.mark.parametrize("title", TITLES)
def test_every_dll_carries_co_op(title):
    with open(os.path.join(UNITY, "prebuilt", title, "PadModes.dll"), "rb") as f:
        dll = f.read()
    assert dll[:2] == b"MZ"
    for s in ("cooperation", "Co-op Play", "TEAM SCORE ", "NEW CO-OP RECORD", ",\"campaign\":", ",\"counts\":{",
              "pad_coop.scores", "co-op: game start - Teams: players 1 and 3 against 2 and 4"):
        assert s.encode("utf-16-le") in dll, (title, s)


# ------------------------------------------------------------------ Godot: the source
def test_godot_reads_the_keys(gd, mj):
    assert '"online": 8' in gd
    m = re.search(r'^const CO_NAMES := \[(.*)\]', gd, re.M)
    assert tuple(x.strip().strip('"') for x in m.group(1).split(",")) == mj.COOP_NAMES
    assert 'rows.append(["Co-op Play", CO_NAMES.duplicate(), co, -2])' in gd
    assert 'text += "coop = %s\\n" % CO_KEYS[co]' in gd
    assert "if lv_hc_on or lv_df_on or co_on or sv_on:" in gd           # sv_on: PAD-2133
    assert 'const CO_RECORDS := "user://pad_coop.scores"' in gd
    assert 're.compile("^[A-Za-z0-9_.-]{1,23}$")' in gd


def test_godot_sides_game_type_and_json(gd, mj):
    sd = _body(gd, "static func co_side_of(coop: int, p: int) -> int:", "\n\n")
    assert "return (p & 1) + 1" in sd
    gt = _body(gd, "static func feed_game_type(", "\n\n")
    assert '"cooperation"' in gt and '"team"' in gt and 'return "standard"' in gt
    assert 'feed_game_type(co_game, maxi(1, feed_players))' in gd
    oj = _body(gd, "func _feed_online_json(o: String) -> String:", "\n\n\n")
    order = [oj.index(x) for x in ('"campaign":', '"team":', '"machine":', '"key":', '"counts":{')]
    assert order == sorted(order)
    st = _body(gd, "func _stop(m: Dictionary, why: String) -> void:", "\n\n\n")
    assert 'why.begins_with("end shot")' in st and st.index("_online(m, 2, -1)") < st.index("_online(m, 3, -1)")


# ------------------------------------------------------------------ Godot: the stories
@pytest.fixture(scope="module")
def t2130():
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    return _load("pad_t2130_godot_for_2137", os.path.join(ROOT, "tests", "test_pad2130_spooky_godot.py"))


@pytest.fixture(scope="module")
def godot(t2130):
    g = t2130._godot()
    if g is None:
        pytest.skip("no Godot 4 here (Linux: PAD_GODOT or godot on PATH; Windows: /opt/Godot_v4* in WSL Ubuntu)")
    return g


DRIVER = """
    extends Node
    var P = null
    func press(n):
        Warden.sw_active.emit(n)
    func release(n):
        Warden.sw_inactive.emit(n)
    func tap(n):
        press(n)
        release(n)
    func ball(p):
        Game.current_player_index = p
        Game.current_player = Game.players[p]
        Game.ball += 1
        Game.ball_started.emit(false)
    func _ready():
        P = get_node("/root/PadModes")
        Game.players = [Game.new_player(), Game.new_player()]
        Game.gameplay_active = true
        Game.game_started.emit()
        ball(0)
        tap(18)
        tap(18)
        Game.players[0].data.score += 1000
        Game.ball_ending.emit()
        ball(1)
        print("STORY banner %s / %s" % [P.labels["title"].text, P.labels["value"].text])
        tap(18)
        Game.players[1].data.score += 3000
        tap(22)
        tap(22)
        Game.ball_ending.emit()
        ball(0)
        tap(18)
        tap(22)
        tap(22)
        Game.ball_ending.emit()
        P.co_see()
        Game.gameplay_active = false
        Game.current_player = null
        Game.players = []
        Game.game_ended.emit()
        print("STORY result %s / %s / %s" % [P.labels["title"].text, P.labels["value"].text, P.labels["timer"].text])
        print("STORY report %s" % P._feed_report_json())
        if FileAccess.file_exists("user://pad_coop.scores"):
            print("STORY records %s" % FileAccess.get_file_as_string("user://pad_coop.scores").replace("\\n", "|"))
        Game.game_started.emit()
        print("STORY next report %s" % P._feed_report_json())
        P.page_show()
        print("STORY page %s / %s" % [P.labels["title"].text, P.labels["value"].text])
        OS.execute("rm", ["-rf", OS.get_user_data_dir()])
        get_tree().quit()
"""

MODE = ("name = Carrot\nstart = spinner\nstart_count = 3\nshots = inlane_left\ncomplete = 2\npoints = 100\n"
        "online = start carrots 1\nonline = shot hits 2 inlane_left\nonline = won wins 1\nonline = end ends 1\n"
        "online = shot bad 1 nowhere\nonline = won bad 1 inlane_left\n")
FEED = "feed http://127.0.0.1:9/pad\nonline Spring Cup 2026\nteam Rockets\nmachine LT-1\nkey k3y\n"


def _run(t2130, godot, tmp_path, coop):
    root = str(tmp_path / "proj")
    t2130._project(root, "pad2137_t_%s" % uuid.uuid4().hex[:10])
    d = os.path.join(root, "pad", "modes")
    for fn in os.listdir(d):
        if fn.endswith(".mode"):
            os.remove(os.path.join(d, fn))
    for fn, text in {"title.cfg": "coop = %s\n" % coop, "1_carrot.mode": MODE, "scorefeed.cfg": FEED}.items():
        with open(os.path.join(d, fn), "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
    with open(os.path.join(root, "driver.gd"), "w", encoding="utf-8", newline="\n") as f:
        f.write(t2130._gd(DRIVER))
    return "\n".join(t2130._story(godot, root, "x"))


def _report(text, tag="STORY report "):
    line = next(ln for ln in text.splitlines() if ln.startswith(tag))
    return json.loads(line[len(tag):]), line


def test_godot_teams_story(t2130, godot, tmp_path):
    text = _run(t2130, godot, tmp_path, "teams")
    assert "co-op: game start - Teams: players 1 and 3 against 2 and 4" in text
    assert "Carrot: start switch spinner hit (2 of 3) - player 1, for team 1" in text
    assert "teams: team 2 up (player 2): its own progress toward the modes Carrot 0" in text
    assert "co-op banner: TEAM 1 1,000  TEAM 2 0 (2 players, player 2 up)" in text
    assert "STORY banner TEAM PLAY / TEAM 1 1,000  TEAM 2 0" in text
    assert "Carrot: start switch spinner hit (1 of 3) - player 2, for team 2" in text
    assert "teams: team 1 up (player 1): its own progress toward the modes Carrot 2" in text
    assert "Carrot: start switch spinner hit (3 of 3) - player 1, for team 1" in text and "Carrot: STARTED" in text
    assert '"Carrot": online start: carrots +1 (now 1)' in text
    assert '"Carrot": online shot: hits +2 (now 4)' in text
    assert '"Carrot": online won: wins +1 (now 1)' in text and '"Carrot": online end: ends +1 (now 1)' in text
    assert "online = shot bad 1 nowhere: no switch nowhere; line ignored" in text
    assert "online = won bad 1 inlane_left: only a shot line names a switch; line ignored" in text
    assert "teams: game over - team 1 (players 1) 1200, team 2 (players 2) 3000: team 2 wins" in text
    assert "STORY result TEAM 2 WINS / TEAM 1 1,200  TEAM 2 3,000" in text
    rep, line = _report(text)
    assert rep["game_type"] == "team" and rep["players"] == 2
    assert line.endswith('"insider":null,"campaign":"Spring Cup 2026","team":"Rockets","machine":"LT-1","key":"k3y",'
                         '"counts":{"carrots":1,"hits":4,"wins":1,"ends":1}}')
    assert "STORY page CO-OP PLAY  (1 of 1) / Teams" in text
    nxt, _ = _report(text, "STORY next report ")
    assert nxt["counts"] == {}                            # each game counts from nothing


def test_godot_coop_story(t2130, godot, tmp_path):
    text = _run(t2130, godot, tmp_path, "on")
    assert "co-op: game start - Co-op: the players are one team" in text
    assert "co-op banner: TEAM SCORE 1,000 (2 players, player 2 up)" in text
    assert "STORY banner CO-OP PLAY / TEAM SCORE 1,000" in text
    # player 2 finishes what player 1 began: the team's starts
    assert "Carrot: start switch spinner hit (3 of 3) - player 2, for the team" in text
    m = re.search(r"co-op: game over - 2 players, team score (\d+), a new record \(record (\d+)\)", text)
    assert m and m.group(1) == m.group(2)
    assert "STORY result CO-OP 2 PLAYERS / " in text and " / NEW CO-OP RECORD" in text
    assert "STORY records # PAD co-op records: players, best team score|2 %s|" % m.group(1) in text
    rep, _ = _report(text)
    assert rep["game_type"] == "cooperation" and rep["campaign"] == "Spring Cup 2026"
    assert "STORY page CO-OP PLAY  (1 of 1) / Co-op" in text
