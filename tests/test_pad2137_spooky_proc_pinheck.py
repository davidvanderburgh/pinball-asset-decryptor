"""PAD-2137: co-op play and teams on the Spooky P-ROC runtime (padmodes_proc.py, which American Pinball and Dutch
Pinball's P-ROC titles load too) and the pinHeck runtime (padheck.c).

title.cfg `coop = on | coop | teams` gives P-ROC a Co-op Play row (Off / Co-op / Teams) on the operator's page;
pinHeck has no menu, so it plays title.cfg's choice (packed in struct pad_data's pad1 byte).  Progress is kept by
side (co-op: everyone side 1; teams: players 1 and 3 / 2 and 4), a 2+ player game shows the team score at each
ball start and the result at its end.  P-ROC also adds online co-op counts to the score feed's report.
"""
import importlib.util
import json
import os
import types

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROC = os.path.join(ROOT, "tools", "spooky_emu", "modes", "proc", "padmodes_proc.py")
PH_DIR = os.path.join(ROOT, "tools", "spooky_emu", "modes", "pinheck")


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def mj():
    return _load("pad_mkjjpmodes_t2137pp", os.path.join(ROOT, "tools", "jjp_emu", "mkjjpmodes.py"))


# ============================================================================ P-ROC: the sums
def test_side_mapping_and_parsing_match_jjp(mj):
    pm = _load("pad_proc_t2137a", PROC)
    assert pm.CO_NAMES == tuple(mj.COOP_NAMES)
    for style in (0, 1, 2):
        for p in range(0, 5):
            assert pm.coop_team(style, p) == mj.coop_team(style, p)
    for v in ("", "off", "on", "coop", "co-op", "teams", "team", "yes", "maybe"):
        bad, got = mj.parse_coop(v)
        assert pm.parse_coop(v) == (None if bad else tuple(got))
    assert pm.side_scores(1, [100, 200, 300]) == {1: 600}
    assert pm.side_scores(2, [100, 200, 300, 400]) == {1: 400, 2: 600}
    assert pm.side_scores(0, [5, 6]) == {1: 5, 2: 6}


def test_online_lines_are_read_as_jjp_reads_them(mj, tmp_path, monkeypatch):
    monkeypatch.setenv("PAD_MODES_LOG", str(tmp_path / "padmodes.log"))
    pm = _load("pad_proc_t2137b", PROC)
    assert pm.parse_online("start rescues 1") == ("start", "rescues", 1, "")
    assert pm.parse_online("shot ramps -2 rampLeft") == ("shot", "ramps", -2, "rampLeft")
    assert pm.parse_online("won modes_won 1") == ("won", "modes_won", 1, "")
    for bad in ("start x 0", "end x 1 rampLeft", "later x 1", "start bad/name 1", "start x", "shot x y"):
        assert pm.parse_online(bad) is None, bad
    many = "\n".join("start c%d 1" % k for k in range(10)) + "\nend nope"
    got = pm.online_lines("1_a.mode", many)
    assert len(got) == pm.ONLINE_MAX == 8 and got[0] == ("start", "c0", 1, "")
    assert "online = end nope" in (tmp_path / "padmodes.log").read_text()
    assert pm.REPEATABLE["online"] == 8


def test_report_json_carries_game_type_and_the_online_fields():
    pm = _load("pad_proc_t2137c", PROC)
    body = '{"a":1,"insider":null}'
    assert pm.online_json(body, "", "", "", "", []) == body
    out = pm.online_json(body, "spring", "red", "m1", "k" * 47, [("rescues", 3), ("ramps", -1)])
    assert out == ('{"a":1,"insider":null,"campaign":"spring","team":"red","machine":"m1","key":"%s",'
                   '"counts":{"rescues":3,"ramps":-1}}' % ("k" * 47))
    # counts without a campaign still go (as jjp_feed.c feed_online_json)
    assert pm.online_json(body, "", "", "", "", [("x", 1)]) == '{"a":1,"insider":null,"counts":{"x":1}}'
    fd = types.SimpleNamespace(title="Rick and Morty", port_name="rick_and_morty-1.0", games=3, challenge=None,
                               players=2, coop=2, campaign="spring", team="red", machine="m1", key="",
                               counts={"rescues": 2}, count_order=["rescues"])
    fd._time = lambda: "null"
    fd._scores = lambda: "[10,20]"
    fd._names = lambda: ""
    fd.game_type = lambda: pm.Feed.game_type(fd)
    got = json.loads(pm.Feed.report_json(fd))
    assert got["game_type"] == "team" and got["campaign"] == "spring" and got["counts"] == {"rescues": 2}
    assert list(got)[-5:] == ["campaign", "team", "machine", "key", "counts"]
    fd.coop = 1
    assert pm.Feed.game_type(fd) == "cooperation"
    fd.players = 1
    assert pm.Feed.game_type(fd) == "standard"
    fd.challenge, fd.players = "x", 2
    assert pm.Feed.game_type(fd) == "challenge"


def test_online_counts_keep_to_eight_and_a_game_in_play(tmp_path, monkeypatch):
    monkeypatch.setenv("PAD_MODES_LOG", str(tmp_path / "padmodes.log"))
    pm = _load("pad_proc_t2137d", PROC)
    fd = types.SimpleNamespace(in_game=False, counts={}, count_order=[], counts_full_said=False)
    add = lambda n, k=1: pm.Feed.online_add(fd, n, k)          # noqa: E731
    assert not add("a")                                         # no game in play
    fd.in_game = True
    assert add("a") and add("a", 2) and fd.counts == {"a": 3}
    for k in range(7):
        assert add("c%d" % k)
    assert not add("ninth") and not add("tenth") and add("a")
    assert len(fd.counts) == 8 and fd.counts["a"] == 4
    assert (tmp_path / "padmodes.log").read_text().count("not kept") == 1


def test_make_feed_reads_the_online_lines(tmp_path, monkeypatch):
    monkeypatch.setenv("PAD_MODES_LOG", str(tmp_path / "padmodes.log"))
    pm = _load("pad_proc_t2137e", PROC)
    (tmp_path / "scorefeed.cfg").write_text("feed http://127.0.0.1:8765/feed\ntitle Rick\nonline %s\nteam red\n"
                                            "machine m1\nkey %s\n" % ("c" * 40, "k" * 60))
    fd = pm.make_feed(str(tmp_path))
    assert (fd.campaign, fd.team, fd.machine, fd.key) == ("c" * 31, "red", "m1", "k" * 47)
    assert 'online co-op - campaign "%s", team "red", machine "m1", with a join key' % ("c" * 31) in \
        (tmp_path / "padmodes.log").read_text()


# ============================================================================ P-ROC: the runtime
class _Sw:
    def __init__(self, name, number=0):
        self.name, self.number = name, number


class _Player:
    def __init__(self):
        self.score = 0


class _Mode(object):
    Game, System = 2, 1

    def __init__(self, game, priority, mode_type=3):
        self.game, self.priority, self.mode_type = game, priority, mode_type
        self.handlers = []

    def add_switch_handler(self, name, event_type, delay, handler):
        self.handlers.append((name, event_type, handler))

    def mode_tick(self):
        return None


class _Queue(list):
    def add(self, mode):
        self.append(mode)

    def remove(self, mode):
        if mode in self:
            list.remove(self, mode)


class _Game:
    def __init__(self):
        self.switches = [_Sw(n, i) for i, n in enumerate(
            ["leftInlane", "rightInlane", "slingRight", "spinner", "flipperLwL", "flipperLwR"])]
        self.players = [_Player(), _Player()]
        self.game_tilted = False
        self.modes = _Queue()
        self.ball = 1
        self.current_player_index = 0
        self.sound = types.SimpleNamespace(sounds={}, play_voice=lambda k: None, play=lambda k: None)

    def current_player(self):
        return self.players[self.current_player_index] if self.ball else None

    def score(self, points):
        self.current_player().score += points
        return points


MODE = "name = A\nstart = leftInlane\nstart_count = 2\nshots = slingRight\nseconds = 20\n"


def _setup(tmp_path, monkeypatch, title, modes, saved=None):
    monkeypatch.setenv("PAD_MODES_LOG", str(tmp_path / "padmodes.log"))
    pm = _load("pad_proc_t2137_rt", PROC)
    game_dir = tmp_path / "game"
    (game_dir / "config").mkdir(parents=True, exist_ok=True)
    if saved:
        (game_dir / "config" / "pad_settings.cfg").write_text(saved)
    d = game_dir / "pad" / "modes"
    d.mkdir(parents=True, exist_ok=True)
    (d / "title.cfg").write_text("game = rick_and_morty\n" + title)
    for fn, text in modes.items():
        (d / fn).write_text(text)
    game = _Game()
    ms, t = pm.load_modes(game, str(d))
    pm.load_levels(t, str(d))
    pm.load_coop(t)
    drawn = []
    monkeypatch.setattr(pm, "panel_layer", lambda g, m, secs, scr=None: drawn.append(m["title"]) or ("p", m["title"]))
    clock = [1000.0]
    monkeypatch.setattr(pm.time, "time", lambda: clock[0])
    r = pm._runtime_class(_Mode)(game, ms, t)
    return pm, r, game, d, clock, drawn


def _log(tmp_path):
    return (tmp_path / "padmodes.log").read_text()


def _turn(r, game, p, clock):
    r.evt_ball_ending()
    game.current_player_index = p - 1
    clock[0] += 5
    r.evt_ball_starting()


def test_co_op_shares_progress_and_banner(tmp_path, monkeypatch):
    pm, r, game, d, clock, drawn = _setup(tmp_path, monkeypatch, "coop = on\n", {"1_a.mode": MODE})
    assert pm.COOP["on"] and pm.COOP["style"] == 1
    r.evt_game_starting()
    r.evt_ball_starting()
    a = r.pad_modes[0]
    r.pad_switch(_Sw("leftInlane"))                 # player 1: start 1 of 2
    assert not a["running"]
    game.players[0].score, game.players[1].score = 1000, 2500
    _turn(r, game, 2, clock)
    assert "co-op: ball start, player 2 (side 1) - TEAM SCORE 3,500" in _log(tmp_path)
    assert "TEAM SCORE" in drawn
    r.pad_switch(_Sw("leftInlane"))                 # player 2 finishes the team's count
    assert a["running"] and "for side 1, start 1 this game" in _log(tmp_path)


def test_teams_keep_their_own_progress_and_result(tmp_path, monkeypatch):
    pm, r, game, d, clock, drawn = _setup(tmp_path, monkeypatch, "coop = teams\n", {"1_a.mode": MODE})
    r.evt_game_starting()
    r.evt_ball_starting()
    a = r.pad_modes[0]
    r.pad_switch(_Sw("leftInlane"))                 # team 1: 1 of 2
    _turn(r, game, 2, clock)
    assert "teams: side 2 up - its modes' progress (was side 1's)" in _log(tmp_path)
    r.pad_switch(_Sw("leftInlane"))                 # team 2: its own 1 of 2
    assert not a["running"]
    _turn(r, game, 1, clock)
    r.pad_switch(_Sw("leftInlane"))                 # team 1: its 2nd
    assert a["running"]
    game.players[0].score, game.players[1].score = 9000, 4000
    r.evt_game_ending()
    assert pm.COOP["result"][0] == "TEAM 1 WINS" and pm.COOP["result"][1] == "TEAM 1 9,000  TEAM 2 4,000"
    assert "teams: game over - team 1 (players 1, 3) 9000, team 2 (players 2) 4000: TEAM 1 WINS" in _log(tmp_path)


def test_co_op_record_is_kept_beside_the_settings(tmp_path, monkeypatch):
    pm, r, game, d, clock, drawn = _setup(tmp_path, monkeypatch, "coop = coop\n", {"1_a.mode": MODE})
    r.evt_game_starting()
    r.evt_ball_starting()
    game.players[0].score, game.players[1].score = 1200, 800
    _turn(r, game, 2, clock)
    r.evt_game_ending()
    assert pm.COOP["result"] == ("CO-OP 2 PLAYERS", "2,000", ["NEW CO-OP RECORD"])
    rec = tmp_path / "game" / "config" / pm.CO_FILE
    assert rec.read_text() == "2 2000\n"
    pm.load_coop({"coop": "coop"})
    assert pm.COOP["best"][2] == 2000


def test_the_page_row_saves_and_the_saved_choice_wins(tmp_path, monkeypatch):
    pm, r, game, d, clock, drawn = _setup(tmp_path, monkeypatch, "coop = on\n", {"1_a.mode": MODE},
                                          saved="coop = teams\n")
    assert pm.COOP["def"] == 1 and pm.COOP["style"] == 2
    rows = pm.page_rows()
    row = [x for x in rows if x[0] == pm.CO_ROW][0]
    assert row[1] == ["Off", "Co-op", "Teams"] and row[2] == 2
    pm.COOP["style"] = 0
    monkeypatch.setattr(pm.os, "rename", os.replace)        # the game's Linux rename replaces; Windows' does not
    pm.save_levels()
    assert "coop = off" in (tmp_path / "game" / "config" / "pad_settings.cfg").read_text()


def test_coop_off_adds_nothing(tmp_path, monkeypatch):
    pm, r, game, d, clock, drawn = _setup(tmp_path, monkeypatch, "", {"1_a.mode": MODE})
    assert not pm.COOP["on"] and not [x for x in pm.page_rows() if x[0] == pm.CO_ROW]
    r.evt_game_starting()
    r.evt_ball_starting()
    _turn(r, game, 2, clock)
    assert "co-op" not in _log(tmp_path) and "TEAM SCORE" not in drawn


def test_online_counts_fire_from_the_mode(tmp_path, monkeypatch):
    pm, r, game, d, clock, drawn = _setup(tmp_path, monkeypatch, "", {"1_a.mode": MODE.replace(
        "start_count = 2\n", "") + "online = start starts 1\nonline = shot slings 2 slingRight\nonline = end ends 1\n"})
    fd = types.SimpleNamespace(in_game=True, counts={}, count_order=[], counts_full_said=False, result=lambda *a: None)
    fd.online_add = lambda n, k: pm.Feed.online_add(fd, n, k)
    monkeypatch.setitem(pm._state, "feed", fd)
    r.pad_feed = lambda *a: None                            # the feed's own calls: not this test's
    r.evt_game_starting()
    r.evt_ball_starting()
    r.pad_switch(_Sw("leftInlane"))
    r.pad_switch(_Sw("slingRight"))
    r.evt_ball_ending()
    assert fd.counts == {"starts": 1, "slings": 2, "ends": 1}
    assert '"A": online shot: slings +2 (now 2)' in _log(tmp_path)


def test_proc_source_facts():
    src = open(PROC, encoding="utf-8").read()
    blk = open(os.path.join(os.path.dirname(PROC), "padblocks_proc.py"), encoding="utf-8").read()
    assert '"side": lambda g: self.pad_side_key()' in src and "self.host.side()" in blk
    # the feed's game end comes after the modes stop, so their "end" counts are in the report
    end = src[src.index("def evt_game_ending"):]
    assert end.index("pad_stop_all") < end.index('pad_feed("game_end")')
    # American Pinball and Dutch Pinball's P-ROC titles load this runtime as it is
    dp = open(os.path.join(ROOT, "tools", "proc_modes", "padmodes_dp.py"), encoding="utf-8").read()
    assert "padmodes_proc" in dp


# ============================================================================ pinHeck
@pytest.fixture(scope="module")
def ph():
    return _load("t2137_pinheck_build", os.path.join(PH_DIR, "pinheck.py"))


@pytest.fixture(scope="module")
def port():
    mk = _load("t2137_mkspkmodes_ph", os.path.join(ROOT, "tools", "spooky_emu", "modes", "mkspkmodes.py"))
    return mk.load_port("jetsons-V004")


def test_pinheck_packs_the_style_in_pad1(ph, port):
    assert ph.coop_style({}) == 0 and ph.coop_style({"coop": "off"}) == 0
    assert ph.coop_style({"coop": "on"}) == ph.coop_style({"coop": "coop"}) == 1
    assert ph.coop_style({"coop": "teams"}) == 2 and ph.coop_style({"coop": "bogus"}) == 0
    data = ph.pack_data([], port)
    assert data[ph.COOP_AT] == 0 and ph.with_coop(data, {"coop": "teams"})[ph.COOP_AT] == 2
    t = ph.H.HOOKS["JET_V004"]
    assert data[ph.COOP_AT - 2] == t.get("lamp_max", 8)          # pad1 follows lamp_max and balls
    src = open(os.path.join(PH_DIR, "pinheck.py"), encoding="utf-8").read()
    assert "data = with_coop(data, title)" in src


def test_pinheck_source_facts():
    src = open(os.path.join(PH_DIR, "padheck.c"), encoding="utf-8").read()
    assert "R.co = D.pad1 <= 2 ? D.pad1 : 0;" in src
    assert "return R.co == 1 ? 1 : R.co == 2 ? ((p - 1) & 1) + 1 : p;" in src
    assert "#define CO_BANNER_MS 4000u" in src and "#define CO_RESULT_MS 10000u" in src
    assert "u32 co_best[3];" in src and "co_other[MAX_MODES]" in src
    assert "typedef char pad_run_fits[sizeof(struct run) <= 0x800 ? 1 : -1];" in src
    assert '"players"' in open(os.path.join(PH_DIR, "hooks.py"), encoding="utf-8").read()
    for stem in ("JET_V004", "DOM_V006", "RZO_V026"):
        m = open(os.path.join(PH_DIR, "prebuilt", "padheck_%s.map" % stem), encoding="utf-8").read()
        assert "GAME_players" in m, stem


def _game(ph, port, modes, title):
    pt = _load("t2137_pinheck_rt", os.path.join(ROOT, "tests", "test_spooky_modes_pinheck.py"))
    from unicorn import UC_HOOK_MEM_WRITE
    rt, head = ph.runtime("JET_V004")
    data = ph.with_coop(ph.pack_data(modes, port) + ph.pack_levels(modes, title) + ph.pack_blocks(modes, port),
                        title)
    tail = rt + b"\xFF" * (head["data"] - ph.H.HOOKS["JET_V004"]["free_flash"] - len(rt)) + data
    g = pt.Game(ph, tail)
    g._uart = bytearray()

    def uart(uc, access, addr, size, value, ud):
        if addr & 0xFFF == 0x020:
            g._uart.append(value & 0xFF)
    g.mu.hook_add(UC_HOOK_MEM_WRITE, uart, begin=0xBF806000, end=0xBF806FFF)
    g.mu.hook_add(UC_HOOK_MEM_WRITE, uart, begin=0x1F806000, end=0x1F806FFF)
    return g


def _ball(g, p, ball):
    g.set8(g.t["ball_active"], 0)
    g.tick(5)
    g.set8(g.t["player"], p)
    g.set8(g.t["ball"], ball)
    g.set8(g.t["ball_active"], 1)
    g.tick(5)


def _scores(g, *s):
    for i, v in enumerate(s):
        g.set32(g.t["score_array"] + 4 * (i + 1), v)


def _game_over(g):
    g.set8(g.t["ball_active"], 0)
    g.tick(5)
    g.set8(g.t["ball"], 0)
    g.tick(5)


PH_MODE = dict(file="1_rush.mode", name="Rush", title="ASTRO RUSH", start="switch_20", start_count="2",
               shots="switch_0", points="1000", seconds="30")


def test_pinheck_teams_keep_their_own_progress(ph, port):
    pytest.importorskip("unicorn")
    g = _game(ph, port, [PH_MODE], {"coop": "teams"})
    g.set8(g.t["players"], 2)
    _ball(g, 1, 1)
    assert "[pad] co-op: game start - Teams (players 1 and 3 against 2 and 4)" in g.log
    g.switch(20)                                            # team 1: 1 of 2
    _scores(g, 5000, 3000)
    _ball(g, 2, 1)
    assert "[pad] teams: team 2 up - its own modes' progress (was team 1" in g.log
    assert "[pad] teams: ball start, player 2 (team 2) - team 1 5000, team 2 3000" in g.log
    g.switch(20)                                            # team 2: its own 1 of 2
    assert "STARTED" not in g.log
    _ball(g, 1, 2)
    g.switch(20)                                            # team 1: its 2nd
    assert "1_rush: STARTED" in g.log and "1_rush: teams: for team 1, start this game 1" in g.log
    _game_over(g)
    assert "[pad] teams: game over - TEAM 1 WINS, team 1 5000, team 2 3000" in g.log


def test_pinheck_co_op_start_score_and_record(ph, port):
    pytest.importorskip("unicorn")
    g = _game(ph, port, [dict(PH_MODE, start_count="1", start_score="7000")], {"coop": "on"})
    g.set8(g.t["players"], 2)
    _ball(g, 1, 1)
    texts = g.calls(2)
    _scores(g, 4000, 0)
    g.tick(5)
    assert "start_score" not in g.log
    _ball(g, 2, 1)
    assert "[pad] co-op: ball start, player 2 - team score 4000" in g.log
    assert g.calls(2) > texts                               # the team score on the text lines
    _scores(g, 4000, 3500)
    g.tick(5)
    assert "1_rush: start_score reached by the team's total 7500" in g.log
    _game_over(g)
    assert "[pad] co-op: game over - 2 players, team score 7500, NEW CO-OP RECORD (was 0" in g.log
    g.tick(20)
    # a second game below it: the record stays (RAM, until the power goes off)
    _scores(g, 100, 100)
    _ball(g, 1, 1)
    _ball(g, 2, 1)
    _game_over(g)
    assert "[pad] co-op: game over - 2 players, team score 200, record 7500" in g.log


def test_pinheck_off_is_the_stock_runtime(ph, port):
    pytest.importorskip("unicorn")
    g = _game(ph, port, [PH_MODE], {})
    g.set8(g.t["players"], 2)
    _ball(g, 1, 1)
    g.switch(20)
    _ball(g, 2, 1)
    g.switch(20)
    assert "1_rush: STARTED" in g.log and "co-op" not in g.log and "teams" not in g.log
