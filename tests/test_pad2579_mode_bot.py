"""PAD-2579: the bot of PAD-2554 on the other makers' games: their switches, the board's helper and the page."""
import glob
import json
import os
import re
import sys
from types import SimpleNamespace as N

import pytest

from pinball_decryptor.core import mode_bot_run as MR
from pinball_decryptor.webui import modes_bot_pages as MP

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "tools", "replay"), os.path.join(ROOT, "tools")]
import boardbot as BB  # noqa: E402


def port_ids():
    out = {}
    for f in glob.glob(os.path.join(ROOT, "tools", "*", "**", "ports", "*.json"), recursive=True):
        with open(f, encoding="utf-8") as h:
            d = json.load(h)
        if isinstance(d, dict) and (d.get("switch_ids") or d.get("switches")):
            out[os.path.basename(f)[:-5]] = d.get("switch_ids") or d["switches"]
    return out


def test_a_miss_never_lands_on_the_cabinet():
    for name in ("tilt", "slamTilt", "coin_1", "credit1", "start_button", "startButton", "start", "launchBall", "flipper_eos_ll",
                 "trough_jam", "shooter_lane", "right_outlane", "volume_up", "menuButton", "up", "exit", "switch_38"):
        assert MP.NOT_A_SHOT.search(name), name


def test_what_a_ball_can_reach_stays():
    for name in ("left_ramp", "ramp_left_enter", "heart_exit", "frank_table_down", "switch_gobstopper_hole", "spinner",
                 "leftOrbit", "drop_bank_left", "standup1", "scoop", "switch_target_tv"):
        assert not MP.NOT_A_SHOT.search(name), name
    from pinball_decryptor.plugins.spooky import custom_modes as SM
    for label, ids in port_ids().items():               # every game keeps something to aim at
        if SM.is_pinheck(label):                        # the bot is not offered there
            continue
        assert sum(not MP.NOT_A_SHOT.search(n) for n in ids) >= 8, label


class Tab(dict):
    """The page, as far as the driver reads it."""

    def __init__(self, page, **state):
        super().__init__({page: dict(on=True, kind="blocks", open="m.mode", **state)})
        self._watch_other, self._watch_live = None, False
        self.window = N(current_mfr=N(key="spooky"), service=lambda name: N())


def test_the_shots_are_the_switches_with_their_numbers():
    program = {"scripts": [{"hat": {"kind": "shot", "shot": "tilt"}, "do": []}]}
    tab = Tab("spk", label="beetlejuice-2026.09.15.11", blocks={"program": program, "choices": {"shots": []}},
              modes=[{"file": "m.mode", "name": "My mode"}])
    page = MP.page_of(tab)
    shots = page.shots()
    assert shots["left_ramp"] == [42] and "start_button" not in shots
    assert "tilt" in shots                              # the mode itself waits for it
    assert page.name("m.mode") == "My mode" and page.name("other.mode") is None


def test_a_run_the_bot_has_ended_is_not_joined():
    stopped = []
    tab = Tab("spk", label="x", blocks={"program": {"scripts": []}})
    tab.window.service = lambda name: N(_stop_async=lambda: stopped.append(1))
    tab._watch_live, tab._bot_fast = True, True
    tab._watch_other = {"page": "spk", "label": "x", "cmd": [], "watched": N(
        files={"m": "m.mode"}, modes={"m": {"program": {"scripts": []}}}, normalize=lambda p: p)}
    page, job = MP.page_of(tab), {"slug": "m.mode", "program": {"scripts": []}, "project": ("spk", "x")}
    assert page.has(job)
    page.give_back()
    assert stopped and not tab._bot_fast and page.has(job) is None


def test_the_helper_is_told_the_numbers():
    said = []
    hands = MR.Hands.__new__(MR.Hands)
    hands.tell = said.append
    hands.ready = hands.told_can = True
    hands._tell_speed = lambda: None
    hands.begin({"left_ramp": [42], "x": None})
    assert json.loads(next(s for s in said if s.startswith("can "))[4:]) == {"left_ramp": [42], "x": None}


@pytest.mark.parametrize("table,want", [
    ({"coin_door": 1, "coin_1": 2, "start_button": 3, "launch_button": 4}, (2, 3, 4)),
    ({"credit1": 5, "startButton": 6, "launchBall": 7}, (5, 6, 7)),
    ({"dswitch_coin_1": 8, "dswitch_start_button": 9}, (8, 9, None)),
])
def test_the_cabinets_keys_are_found_by_name(table, want):
    assert tuple(BB.pick(table, k) for k in ("coin", "start", "launch")) == want


class Board:
    def __init__(self):
        self.did, self.game_on = [], None

    def balls(self):
        return 1, False

    def switch(self, n, on):
        self.did.append((n, on))

    def plunge(self):
        self.did.append("plunge")

    def drain(self):
        self.did.append("drain")

    def close(self):
        self.did.append("closed")


def test_a_boards_hands(tmp_path):
    board = Board()
    rig = BB.Rig(board, str(tmp_path), str(tmp_path), {"left_ramp": 4, "coin_1": 1, "start": 2, "launch": 3})
    assert rig.balls() == (1, False) and rig.find("left_ramp") == 4 and rig.find("none") is None
    rig.wake()
    assert board.did == [(3, True), (3, False)]
    rig.touch("m.start")
    assert os.listdir(str(tmp_path)) == ["m.start"]     # whole at once: no half-written trigger is ever seen
    rig.drain()
    rig.close()
    assert board.did[-2:] == ["drain", "closed"]


def test_a_run_that_is_not_ours_is_refused(tmp_path):
    (tmp_path / "watch.id").write_text("another")
    with pytest.raises(ValueError, match="Another game"):
        BB.make("dp", str(tmp_path), str(tmp_path), "mine")


def test_every_runtime_writes_the_log_the_app_reads():
    """The words the app goes by are in each maker's own runtime."""
    read = {n: open(os.path.join(ROOT, "tools", *n.split("/")), encoding="utf-8").read() for n in (
        "jjp_emu/blk_rt.h", "spooky_emu/modes/unity/PadModes.cs")}
    read.update({f: open(f, encoding="utf-8").read() for f in glob.glob(
        os.path.join(ROOT, "tools", "**", "pad_modes.gd"), recursive=True) + glob.glob(
        os.path.join(ROOT, "tools", "**", "padmodes_proc.py"), recursive=True)})
    assert len(read) >= 4
    for name, text in read.items():
        assert "mode.log" in text or "bot_log" in text, name
    for line, rx in (("1200 [bot_a] START (60 s)", MR.START_RE), ("9000 [bot_a] END (its blocks): 3 shots, total 8000", MR.END_RE),
                     ("5 [bot_a] not started: bot_b is running", MR.NOT_RE)):
        assert rx.search(line.split("] ", 1)[1]), line


def test_each_maker_has_its_helper():
    for folder in ("spooky_emu", "spooky_emu/proc", "bof_emu", "pb_emu", "pbio_emu", "ap_emu", "dp_emu", "jjp_emu"):
        with open(os.path.join(ROOT, "tools", *folder.split("/"), "modebot.sh"), "rb") as f:
            text = f.read()
        assert b"\r" not in text and b"boardbot.py" in text, folder


@pytest.mark.parametrize("no,sent", [("no ball is in play", ["start m", "start m"]),
                                     ("the game's toon_satan is running", ["start m", "drain", "start m"])])
def test_a_refused_start_waits_for_the_next_ball(no, sent):
    hands = N(ball="rest", logs=[], told=[], waits=[])
    hands.tell = hands.told.append
    hands.wait = lambda *_a: None

    def until(ok, _s, _why, _real=0.0):
        if hands.told and hands.told[-1].startswith("start") and not hands.logs and hands.ball == "rest":
            hands.logs.append("no" if hands.told.count("start m") == 1 else "yes")
        elif hands.ball == "rest" and not ok():
            hands.waits.append(1)
    hands.until = until
    pl = MR.Player.__new__(MR.Player)
    pl.h, pl.slug, pl.others = hands, "m", {}
    pl.live, pl.tell, pl._hits, pl._on_flipper = (lambda: {}), (lambda *_a: None), (lambda: {"a": 1}), (lambda _n: None)
    pl._peek = lambda _re: bool(hands.logs)

    def log(rx):
        if rx is MR.START_RE:
            return (5.0, None) if hands.logs == ["yes"] else None
        return (5.0, re.match("(.*)", no))
    pl._log = log
    assert pl._start(1) == (5.0, {"a": 1})
    assert hands.told == sent and hands.waits == [1]


@pytest.mark.parametrize("space,want", [("pid:[7]", 910), ("pid:[1]", None)])
def test_a_boxed_games_number_is_found_from_outside(tmp_path, monkeypatch, space, want):
    import blkwatch_core as W
    (tmp_path / "rig3").mkdir()
    (tmp_path / "box3").mkdir()
    (tmp_path / "box3" / "game.pid").write_text("900\n")
    spaces = {"900": space, "910": space, "self": "pid:[1]", "44": "pid:[1]"}
    inside = {"900": "1", "910": "44", "44": "44"}
    monkeypatch.setattr(W, "_pread", lambda p, _n: open(p, "rb").read())    # Windows has no os.pread
    monkeypatch.setattr(W.os, "readlink", lambda p: spaces[p.split("/")[2]], raising=False)
    real_list = os.listdir
    monkeypatch.setattr(W.os, "listdir", lambda p: ["44", "900", "910", "x"] if p == "/proc" else real_list(p))
    import builtins
    import io
    real = builtins.open

    def fake(p, *a, **k):
        if str(p).startswith("/proc/"):
            n = str(p).split("/")[2]
            return io.StringIO("Name:\tgame\nNSpid:\t%s\t%s\n" % (n, inside[n]))
        return real(p, *a, **k)
    monkeypatch.setattr(builtins, "open", fake)
    known = {}
    assert W.boxed_pid(str(tmp_path / "rig3" / "game.pid"), 44, known) == want
    assert known == ({(space, 44): 910} if want else {})


def test_spike_3_gets_past_guided_setup_before_the_coins():
    with open(os.path.join(ROOT, "tools", "spike3_emu", "modebot.py"), encoding="utf-8") as f:
        text = f.read()
    body = text.split("def start_game(self):", 1)[1]
    assert body.index("self._past_guided()") < body.index("LEFT COIN")


def test_american_pinballs_switches_are_read_once_the_game_wrote_them(tmp_path):
    ap = BB.Ap.__new__(BB.Ap)
    ap.c = N(rig=str(tmp_path), active=lambda: {48, 49, 56})
    now = {"switches": [{"name": "trough2", "n": 48}, {"name": "trough3", "n": 49}, {"name": "shooter", "n": 56}]}
    for name, text, at in (("switches.json", json.dumps(now), 100), ("active", "48 49 56", 101), ("game.pid", "7", 200)):
        (tmp_path / name).write_text(text)
        os.utime(tmp_path / name, (at, at))
    assert not ap._booted()                         # the files a game before this one left
    os.utime(tmp_path / "active", (300, 300))
    assert not ap._booted()
    os.utime(tmp_path / "switches.json", (290, 290))
    assert ap._booted() and ap.trough == {48, 49}


def test_a_ball_gets_real_time_however_fast_the_game_runs(monkeypatch):
    clock = {"real": 0.0}
    monkeypatch.setattr(MR.time, "monotonic", lambda: clock["real"])
    h = MR.Hands.__new__(MR.Hands)
    h.now = 0.0

    def look(*_a):
        clock["real"] += 1.0
        h.now += 4.0
    h.look = look
    with pytest.raises(MR.BotError):
        h.until(lambda: False, 150.0, "no ball", 100.0)
    assert clock["real"] > 100.0


@pytest.mark.parametrize("windowed", [True, False])
def test_jersey_jacks_coils_are_answered_by_one_only(monkeypatch, windowed):
    """The switch window's feeder puts the ball in the lane; in a hidden run, which has none, the bot does."""
    j = BB.Jjp.__new__(BB.Jjp)
    polled = []
    j.q, j.pid, j.windowed, j.sought = [], "", not windowed, -99.0
    j.f = N(poll=lambda: polled.append(1), in_play=lambda: 1, lane_made=lambda: False)
    monkeypatch.setattr(j, "_window", lambda: windowed, raising=False)
    assert j.balls() == (1, False)
    assert bool(polled) is not windowed


def test_the_big_lebowskis_box_brings_the_mode_runtime():
    """Its run is boxed for save states (PAD-2523): what its script copies for custom modes has to be in there."""
    def read(*p):
        with open(os.path.join(ROOT, "tools", *p), encoding="utf-8") as f:
            return f.read()
    has = re.search(r'R_TOOLS="(dp_emu [^"]*)"', read("xbox_emu", "boxrigs.sh")).group(1)
    has = has.replace("$common", re.search(r'common="([^"]*)"', read("xbox_emu", "boxrigs.sh")).group(1)).split()
    wants = re.findall(r'"\$_T/([^"]+?)/?"', read("dp_emu", "run_game.sh"))
    assert len(wants) > 8
    for w in wants:
        assert any(w == h or w.startswith(h + "/") for h in has), w


def test_a_ball_seen_by_two_switches_at_once_is_one_ball():
    c = BB.C.Count()
    assert c.out(6, 0.0) == 0 and c.out(5, 1.0) == 1
    assert c.out(7, 2.0) == 0 and c.out(7, 2.4) == 0        # it rolls into the trough
    assert c.out(6, 2.5) == 0
    assert c.out(7, 3.0) == 0 and c.out(7, 4.1) == 0 and c.out(6, 5.0) == 1     # there really are seven


def test_a_game_still_coming_up_is_waited_for(monkeypatch, capsys):
    clock = {"t": 0.0}
    monkeypatch.setattr(BB.C.time, "monotonic", lambda: clock["t"])
    monkeypatch.setattr(BB.C.time, "sleep", lambda s: clock.__setitem__("t", clock["t"] + s))
    tries = []

    def make():
        tries.append(1)
        if len(tries) < 5:
            raise OSError("no board")
        raise ValueError("found it")
    assert BB.C.main(make) == 2 and len(tries) == 5
    assert json.loads(capsys.readouterr().out)["fatal"] == "found it"


@pytest.mark.parametrize("why, told", [("the game's own mode", ["drain"]), ("finished", [])])
def test_a_play_the_games_own_mode_cut_short_is_followed_by_a_new_ball(why, told):
    sent, p = [], MR.Player.__new__(MR.Player)
    p.h = N(now=5.0, ball="none", tell=sent.append, until=lambda *_a: None, wait=lambda *_a: None)
    p.brain, p.slug = N(new_play=lambda: None), "m"
    p.report = N(finish=set())
    p._start = lambda _n: (0, {})
    p._hits = dict
    p._peek = lambda _r: True
    p._log = lambda _r: (1000, N(group=lambda i: (None, why, "0")[i]))
    play = p.play(1)
    assert (play.how == "stock") is bool(told) and sent == told


def test_a_run_being_put_away_is_not_played_in():
    """The next bot, pressed the moment the last one is done: that one's run still says it is up."""
    looks, tried = [], []
    tab = N(_tryit={"state": "live", "reason": ""}, _tryit_working=False)

    def emulate():
        looks.append(1)
        if len(looks) == 3:
            tab._tryit["state"] = "ended"
        return {"busy": len(looks) < 3, "up": len(looks) < 3}
    tab._emulate_state = emulate
    tab._running_fn, tab._emu = lambda: len(looks) < 3, lambda: None

    def on_try():
        tried.append(1)
        tab._tryit["state"] = "live"
    tab.on_try = on_try

    def wait(_job, what, *_a):
        for _i in range(9):
            got = what()
            if got:
                return got
        raise AssertionError("waits forever")
    page = MP.SternPage.__new__(MP.SternPage)
    page.tab, page.has, page._live = tab, lambda _j: {"x": 1}, lambda: {"x": 1}
    page.ready(N(_bot_ui=lambda f: f(), _bot_wait=wait, _bot_say=lambda *_a, **_k: None, _bot_words=lambda *_a: None),
               {"slug": "m"})
    assert tried == [1]


def test_the_rigs_scripts_give_a_hidden_or_boxed_run_what_the_bot_reads():
    def read(*p):
        with open(os.path.join(ROOT, "tools", *p), encoding="utf-8") as f:
            return f.read()
    assert '--serve "$SPP_RIG/ctl.sock"' in read("spooky_emu", "proc", "modebot.sh")    # hidden: no window opened it
    assert '"$1/../watch.id" "$d/"' in read("xbox_emu", "box.sh")
    assert '"$PADMODES_DIR/../watch.id"' in read("dp_emu", "run_game.sh")


def test_a_game_the_status_check_missed_is_stopped_too():
    launched, stops = [1], []

    def stop():
        stops.append(1)
        launched.clear()
    tab = N(_running_fn=lambda: False, _tryit_working=False, _emu=lambda: N(_launched=lambda: bool(launched), stop=stop))
    page = MP.SternPage.__new__(MP.SternPage)
    page.tab = tab
    assert page._there()
    page.give_back()
    assert stops == [1] and not page._there()


def test_a_run_that_went_away_leaves_no_numbers_to_read():
    from pinball_decryptor.core import mode_bot as MB
    b = MB.Brain.__new__(MB.Brain)
    b.sim = N(vars={}, timers={}, _vc_sync=lambda: None, has_clock=False, now=0)
    b.sync({}, ((), ()))
    assert b.sim.timers == {}


@pytest.mark.parametrize("n, then", [(1, 4.0), (2, 2.0)])
def test_a_game_that_falls_behind_is_slowed_down(monkeypatch, n, then):
    clock, paces = {"real": 0.0}, []
    monkeypatch.setattr(MR.time, "monotonic", lambda: clock["real"])
    h = MR.Hands.__new__(MR.Hands)
    h.now, h.ball, h.speed = 0.0, "none", lambda: 4.0

    def look(*_a):
        clock["real"] += 1.0
        h.now += min(h.speed(), h.pace)
        paces.append(h.pace)
        if paces.count(1.0) == 5:                       # it caught up
            h.ball = "rest"
    h.look = look
    p = MR.Player.__new__(MR.Player)
    p.h, p.tell = h, lambda *_a: None
    p._on_flipper(n)
    assert h.ball == "rest" and h.pace == then and clock["real"] < (MR.LOAD_S if n == 1 else MR.LATE_S) + 10


def test_a_game_that_is_over_for_a_moment_between_balls_gets_no_second_player():
    """Guns N' Roses says "no game" for a second or more at the end of each ball: Start then adds a player."""
    C, clock, told = BB.C, {"t": 0.0}, []

    class Fake(C.Rig):
        now = staticmethod(lambda: clock["t"])
        balls = staticmethod(lambda: (int(tail.on), False))
        start_game = staticmethod(lambda: told.append("start"))
        enter = staticmethod(lambda: told.append("enter"))
    tail = N(on=False, lines=lambda: [])
    bot = C.Bot(Fake(), tail, lambda _d: None)
    bot.real = lambda: clock["t"]
    bot.playing = True

    def run(s):
        for _i in range(int(s * 10)):
            clock["t"] += 0.1
            bot.tick()
    run(3)
    assert told == ["start"]                    # the first game waits for nothing
    tail.on = True
    run(3)
    tail.on = False
    run(5)
    tail.on = True
    run(2)
    assert told == ["start"]                    # that was the end of a ball
    tail.on = False
    run(30)
    assert told[1] == "start" and set(told[2:]) == {"enter"}    # over: a new game, and the letters of a high score


def test_a_ball_is_served_at_normal_speed_where_the_game_needs_it():
    """Rick and Morty's loop, sped up, fires a ball out of its lane before it counted it."""
    C, asked, had = BB.C, [], [(0, False)]

    class Fake(C.Rig):
        serve_speed = 1.0
        now = staticmethod(lambda: 0.0)
        balls = staticmethod(lambda: had[0])
        set_speed = staticmethod(asked.append)
    tail = N(on=False, lines=lambda: [])
    bot = C.Bot(Fake(), tail, lambda _d: None)
    bot.command("speed 4")
    for on, now in ((True, (0, False)), (True, (1, True)), (True, (1, False)), (True, (0, False)), (False, (0, False))):
        tail.on, had[0] = on, now
        bot.tick()
    assert asked == [4.0, 1.0, 4.0, 1.0, 4.0]
    asked.clear()
    bot.r.serve_speed = None
    tail.on = True
    bot.tick()
    assert asked == []


def test_a_game_that_wants_its_launch_button_gets_it(monkeypatch):
    r, did, clock = BB.Rig.__new__(BB.Rig), [], [10.0]
    r.keys, r.by_button, r.pressed, r.b = {"launch": 11}, True, -99.0, N(plunge=lambda: did.append("by hand"))
    monkeypatch.setattr(r, "now", lambda: clock[0], raising=False)
    monkeypatch.setattr(r, "_tap", did.append, raising=False)
    for t in (10.0, 12.0, 14.0, 40.0):
        clock[0] = t
        r.plunge()
    assert did == [11, "by hand", 11, 11]       # the button did nothing the first time
    r.by_button = False
    r.plunge()
    assert did[-1] == "by hand"


def test_a_p_roc_game_says_that_it_is_over():
    """Its runtime is taken off the game then, so its own look at the game never sees it."""
    sys.path.insert(0, os.path.join(ROOT, "tools", "spooky_emu", "modes", "proc"))
    try:
        import padblocks_proc as PB
    finally:
        sys.path.pop(0)
    over = next(c for c in vars(PB).values() if hasattr(c, "bot_game_over")).bot_game_over
    said = []
    me = N(watched=[1], bot_game=1, bot_log=lambda _m, text: said.append(text))
    over(me)
    over(me)
    assert said == ["game: in_game 1 -> 0"] and BB.C.GAME_RE.match("5 [mode] " + said[0]).group(1) == "0"
