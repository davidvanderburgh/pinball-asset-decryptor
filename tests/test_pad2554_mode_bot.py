"""PAD-2554: a bot plays a Blocks mode and says whether it can be finished."""
import json
import os
import sys

import pytest

from pinball_decryptor.core import block_watch as BW
from pinball_decryptor.core import mode_bot as MB
from pinball_decryptor.core import mode_bot_run as MR
from pinball_decryptor.core import rigslot
from pinball_decryptor.plugins.stern import block_modes as BM
from pinball_decryptor.plugins.stern import blocks_sim as BS
from pinball_decryptor.webui import emu_windows as EW

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EMU = os.path.join(ROOT, "tools", "spike2_emu")

for _p in (os.path.dirname(os.path.abspath(__file__)), EMU):
    if _p not in sys.path:
        sys.path.insert(0, _p)
from test_autoplay import driver, gz_tables  # noqa: E402,F401
from test_webui_modes import _card_project, _project, _wait, preview_on, web_app  # noqa: E402,F401
import modebot  # noqa: E402
import shotmap  # noqa: E402

num = lambda v: {"k": "num", "v": v}                                        # noqa: E731
var = lambda n: {"k": "var", "name": n}                                     # noqa: E731
is_ = lambda n, v: {"k": "cmp", "op": "=", "a": var(n), "b": num(v)}        # noqa: E731
shot = lambda n, *do: {"hat": {"kind": "shot", "shot": n, "when": "running"}, "do": list(do)}   # noqa: E731
START = {"hat": {"kind": "shot", "shot": "Left ramp", "when": "idle"}, "do": [{"op": "start_mode"}]}
CAN = ["Left ramp", "Right ramp", "Left spinner", "Right spinner", "Maser Cannon"]


def set_(v, n):
    return {"op": "set", "var": v, "value": num(n)}


def mode_a():
    """Left ramp, Right ramp, then the Maser Cannon: it can be finished."""
    return BM.normalize({"name": "CAN DO", "seconds": 60, "vars": [{"name": "stage", "reset": "mode"}], "scripts": [
        START,
        shot("Left ramp", {"op": "if", "cond": is_("stage", 0), "then": [set_("stage", 1), {"op": "score", "points": num(1000000)}]}),
        shot("Right ramp", {"op": "if", "cond": is_("stage", 1), "then": [set_("stage", 2), {"op": "score", "points": num(2000000)}]}),
        shot("Maser Cannon", {"op": "if", "cond": is_("stage", 2), "then": [
            {"op": "score", "points": num(5000000)}, {"op": "end_mode", "won": True}]})]})


def mode_b():
    """The same, but the last stage waits for a number no block ever sets."""
    p = json.loads(json.dumps(mode_a()).replace("CAN DO", "CANNOT"))
    p["scripts"][3]["do"][0]["cond"]["b"]["v"] = 3
    return BM.normalize(p)


def play_on_the_desk(program, plays=20, skill="average", can=CAN):
    """The whole bot with the desk model standing in for the game."""
    rep = MB.Report(program, can, skill, plays)
    brain = MB.Brain(program, BS.Sim(program), can, skill, seed=5)
    for n in range(plays):
        brain.new_play()
        game = Game(program).watch()
        game.start()
        play, hits = MB.Play(n + 1), game.hits_of
        why, secs = "", 0.0
        while game.running and secs < MB.GIVE_UP_S:
            want = brain.pick()
            assert want != ""
            secs += 2.5
            game.advance(2500)
            brain.passed(2500)
            if want is None or not game.running:
                continue
            play.aim(want)
            how, made = brain.roll(want)
            if how == "drain":
                why = "ball over"
                break
            if made:
                game.shot(made)
                play.flew(made)
                brain.flew(made, bool(play.count(hits)))
        play.count(hits)
        rep.add(play.end(why or ("a block" if game.ended_by else "time ran out"), game.points, secs, rep.finish))
    return rep


class Game(BS.Sim):
    """The desk model as the running game: it counts its blocks, as the probes in a real build do."""

    def watch(self):
        self.hits_of, self.ids = {}, {id(b): n for n, (_p, b) in enumerate(BW.block_ids(self.p))}
        return self

    def run(self, stack):
        for b in stack or []:
            n = self.ids.get(id(b))
            self.hits_of[n] = self.hits_of.get(n, 0) + 1
            super().run([b])


def test_a_mode_that_can_be_finished_is_finished():
    rep = play_on_the_desk(mode_a())
    st = rep.state()
    assert st["plays"] == st["counted"] == 20
    assert st["can_finish"]
    assert st["finished"] >= 10
    assert st["done_secs"]["mid"] < 60 and st["score"]["high"] == 8000000
    assert {r["name"]: r["status"] for r in st["shots"]} == {
        "Left ramp": "made", "Right ramp": "made", "Maser Cannon": "made"}


def test_a_stage_nobody_can_reach_is_named():
    st = play_on_the_desk(mode_b()).state()
    assert st["finished"] == 0
    first = st["shots"][0]
    assert first["name"] == "Maser Cannon" and first["status"] == "never" and first["flown"] > 0
    assert [r["status"] for r in st["shots"][1:]] == ["made", "made"]


def test_a_shot_the_bot_cannot_hit_is_said_so():
    st = play_on_the_desk(mode_a(), can=["Left ramp", "Right ramp"]).state()
    assert st["finished"] == 0
    assert st["shots"][0]["name"] == "Maser Cannon" and st["shots"][0]["status"] == "cannot"


def test_a_better_bot_finishes_more():
    got = [play_on_the_desk(mode_a(), 40, k).state()["finished"] for k in ("beginner", "average", "good")]
    assert got[0] < got[1] < got[2]


# ---------------------------------------------------------------- the plays, over the helper's lines
class FakeHelper:
    """tryit.sh bot and the game behind it: the desk model plays, the clock runs as fast as it is read."""

    def __init__(self, program, slug, live, refuse="", title=None):
        self.program, self.slug, self.live, self.refuse = program, slug, live, refuse
        self.title = title or program["name"]
        self.t, self.out, self.said, self.over = 0.0, [{"ready": "godzilla_le", "routes": 9, "t": 0}], [], False
        self.game, self.busy, self.ball, self.hits = None, 0.0, "none", {}
        self.stdin, self.stdout, self.waited = self, self._lines(), False

    # the app's side
    def write(self, text):
        self.said.append(text.strip())

    def flush(self):
        pass

    def close(self):
        self.over = True

    def wait(self, _t=None):
        self.waited = True

    def _say(self, **d):
        self.out.append(d)

    def _log(self, text):
        self._say(log=[int(self.t * 1000), self.title, text])

    def _tell(self):
        g = self.game
        hits = dict(self.hits)
        for i, c in (g.hits_of if g else {}).items():
            hits[i] = hits.get(i, 0) + c
        names = [v["name"] for v in self.program["vars"]]
        self.live[self.slug] = {"on": bool(g), "hits": hits, "timers": [], "player": 1, "held": None, "ran": [],
                                "secs": g.clock // 1000 if g else 0, "vars": [g.vars[n] for n in names] if g else []}

    def _end(self, why):
        self._tell()
        self._log("END (%s): 3 scores, total %d" % (why, self.game.points))
        self.hits, self.game = self.live[self.slug]["hits"], None
        self._tell()

    def _do(self, line):
        op, _, arg = line.partition(" ")
        if op == "can":
            self._say(can={n: n for n in json.loads(arg) if n in CAN})
        elif op == "start":
            if self.refuse:
                self._log("not started: " + self.refuse)
            else:
                self.game = Game(self.program).watch()
                self.game.start()
                self._log("START (test trigger): player 1")
                self._tell()
        elif op == "stop" and self.game:
            self._end("stopped by hand")
        elif op in ("shoot", "soft", "drain"):
            self.ball, self.busy = "play", self.t + 1.0
            self._say(ball="play", t=self.t)
            if op == "shoot" and self.game:
                self.game.shot(arg)
                self._tell()
                if not self.game.running:
                    self._end("a block")
            if op == "drain" and self.game:
                self._end("ball over")
            self._after = {"done": op, "shot": arg}

    _after = None

    def _lines(self):
        import time
        done = 0
        while not self.over:
            while len(self.said) > done:
                self._do(self.said[done])
                done += 1
            self.t = round(self.t + 0.1, 2)
            if self.game:
                self.game.advance(100)
                self._tell()
                if not self.game.running:
                    self._end("time ran out")
            if self.ball != "rest" and self.t >= self.busy:
                self.ball = "rest"
                if self._after:
                    self._say(**dict(self._after, ball="rest", t=self.t))
                    self._after = None
                self._say(ball="rest", t=self.t)
            self._say(now=self.t)
            out, self.out = self.out, []
            for d in out:
                yield json.dumps(d) + "\n"
            time.sleep(0.0002)


def player(program, plays=20, skill="average", **kw):
    live = {}
    fake = FakeHelper(program, "m", live, **kw)
    fake._tell()
    hands = MR.Hands(fake)
    hands.begin(CAN + ["Left bank"])
    rep = MB.Report(program, hands.can, skill, plays)
    brain = MB.Brain(program, BS.Sim(program), hands.can, skill, seed=5)
    return fake, MR.Player(hands, brain, rep, lambda: live["m"], "m", program["name"],
                           ([v["name"] for v in program["vars"]], []), seed=5), rep


@pytest.fixture(autouse=True)
def helpers_end(monkeypatch):
    """Every fake helper is over when its test is: the thread reading one polled on for the rest of the run (PAD-2674)."""
    made, init = [], FakeHelper.__init__

    def start(self, *a, **kw):
        made.append(self)
        init(self, *a, **kw)
    monkeypatch.setattr(FakeHelper, "__init__", start)
    yield
    for h in made:
        h.over = True


@pytest.fixture
def quick(monkeypatch):
    monkeypatch.setattr(MR, "SEEN_S", 0.0)


def test_twenty_plays_over_the_helper(quick):
    fake, pl, rep = player(mode_a())
    pl.run()
    st = rep.state()
    assert st["plays"] == 20 and st["finished"] >= 10
    assert fake.said[1:3] == ["speed 4", "play 1"] and sum(s == "start m" for s in fake.said) == 20
    assert {r["status"] for r in st["shots"]} == {"made"}
    for row in st["rows"]:                      # each play's own points, though the counts go on from play to play
        assert row["score"] == 8000000 if row["how"] == "finished" else row["score"] < 8000000


def test_the_stage_nobody_reaches_over_the_helper(quick):
    _f, pl, rep = player(mode_b(), 6, "good")
    pl.run()
    st = rep.state()
    assert st["finished"] == 0 and st["shots"][0]["name"] == "Maser Cannon" and st["shots"][0]["status"] == "never"


def test_a_mode_with_no_end_and_no_clock_is_given_up(quick):
    p = BM.normalize({"name": "FOREVER", "seconds": 0, "vars": [], "scripts": [
        START, shot("Left ramp", {"op": "score", "points": num(1000)})]})
    fake, pl, rep = player(p, 2, "good")
    pl.brain.skill = (1.0, 0.0)
    pl.run()
    st = rep.state()
    assert not st["can_finish"] and {e["how"] for e in st["ends"]} == {"gave_up"} and fake.said.count("stop m") == 2
    assert all(r["score"] > 1000 and r["secs"] >= MB.GIVE_UP_S for r in st["rows"])


def test_a_start_the_game_refuses_says_its_words(quick):
    _f, pl, _r = player(mode_a(), 2, refuse="it runs inside Rodan, which is not running")
    with pytest.raises(MR.BotError, match="runs inside Rodan"):
        pl.run()


def test_another_of_the_users_modes_in_the_way_is_stopped(quick):
    fake, pl, rep = player(mode_a(), 2, refuse="OTHER ONE is running")
    pl.others = {"OTHER ONE": "other"}
    do = fake._do

    def stop(line):
        if line == "stop other":
            fake.refuse = ""
        do(line)
    fake._do = stop
    pl.run()
    assert rep.state()["plays"] == 2 and fake.said.count("stop other") == 1


def test_the_game_going_away_and_stop_are_told_apart(quick):
    fake, pl, _r = player(mode_a())
    fake.over = True
    with pytest.raises(MR.BotError, match="ended"):
        pl.run()
    _f, pl, _r = player(mode_a())
    pl.h.stopped = lambda: True
    with pytest.raises(MR.Stopped):
        pl.run()


# ---------------------------------------------------------------- the tab
def tab_of(w):
    return w.window.service("modes")


def _godzilla(tmp_path, w):
    proj = _card_project(tmp_path / "gz", "godzilla_le-1_17_0.raw")
    _project(w, proj)
    slug = BM.new_blocks_mode(proj, "CAN DO", example="ramps")[0]
    BM.save(proj, slug, mode_a())
    tab_of(w).ctx.loop.post(tab_of(w).refresh)
    w.call("modes.select", slug, "code")
    return proj, slug


def test_the_tab_lets_the_bot_play_the_open_mode(tmp_path, preview_on, monkeypatch, quick):
    with web_app(tmp_path, mfr="stern") as w:
        _proj, slug = _godzilla(tmp_path, w)
        tab = tab_of(w)
        assert _wait(w, lambda: (w.state("modes").get("bot") or {}).get("offer"))
        assert w.state("modes")["bot"]["state"] == "idle"
        up, tried, stopped, made = [], [], [], []

        class Emu:
            launch_with = None

            def stop(self):
                up.clear()
                stopped.append(1)

        def on_try():
            tried.append(1)
            up.append(1)
            program = BM.load(tab.project(), slug)
            tab._watch = BW.Watch({slug: {"program": program, "paths": [], "vars": ["stage"], "timers": []}})
            tab._tryit_live = {"project": tab.project(), "codes": [slug], "watch": tab._watch.modes}
            tab._tryit = {"state": "live", "reason": ""}

        def popen(cmd, **_k):
            assert cmd[-1] == "bot"
            made.append(FakeHelper(BM.load(tab.project(), slug), slug, tab._watch.live))
            made[-1]._tell()
            return made[-1]
        monkeypatch.setattr(tab, "on_try", on_try)
        monkeypatch.setattr(tab, "_running_fn", lambda: bool(up))
        monkeypatch.setattr(tab, "_emu", lambda: Emu())
        monkeypatch.setattr(tab, "_watch_follow", lambda: None)
        tab._bot_popen = popen
        assert w.call("modes.bot_start", 3, "good")
        assert _wait(w, lambda: w.state("modes")["bot"]["state"] in ("done", "failed"), 60)
        b = w.state("modes")["bot"]
        assert b["state"] == "done", b["text"]
        assert b["report"]["plays"] == 3 and b["name"] == "CAN DO" and not b["changed"]
        assert w.chips() == {"bot:" + slug: "done"}
        w.call("ui.select_tab", "audio")
        assert w.call("dock.open", "bot:" + slug) is True and w.state("shell")["tab"] == "modes"
        assert tried == [1] and _wait(w, lambda: stopped == [1]) and made[0].waited
        # an edit: the report stays, and says that it is about the mode as it was
        w.call("modes.blocks_save", slug, mode_b())
        assert _wait(w, lambda: w.state("modes")["bot"]["changed"])
        assert w.state("modes")["bot"]["report"]["plays"] == 3


def test_watching_slows_the_game_and_brings_the_windows_forward(tmp_path, preview_on, monkeypatch):
    with web_app(tmp_path, mfr="stern") as w:
        _godzilla(tmp_path, w)
        tab = tab_of(w)
        assert _wait(w, lambda: (w.state("modes").get("bot") or {}).get("offer"))
        assert not w.call("modes.bot_watch", True)                      # nothing plays
        asked, there = [], {"game": True, "field": False}
        monkeypatch.setattr(EW, "to_front", lambda: asked.append(1) or there)
        monkeypatch.setattr(rigslot, "hidden", lambda: False)
        monkeypatch.setattr(tab, "_bot_work", lambda job: None)
        assert w.call("modes.bot_start", 2, "good", True)
        assert _wait(w, lambda: w.state("modes")["bot"]["watch"]) and not asked     # not before it plays
        tab._bot["state"] = "playing"
        assert w.call("modes.bot_watch", False) and not asked
        assert w.call("modes.bot_watch", True) and asked == [1]
        assert "playfield window is closed" in w.state("modes")["bot"]["note"]


def test_the_speed_follows_the_tick_while_it_plays(quick):
    fake = FakeHelper(mode_a(), "m", {})
    k = [4]
    hands = MR.Hands(fake, speed=lambda: k[0])
    hands.begin(CAN)
    hands.wait(1.0)
    k[0] = 1
    hands.wait(1.0)
    hands.wait(1.0)
    assert [s for s in fake.said if s.startswith("speed")] == ["speed 4", "speed 1"]


def test_which_windows_come_forward():
    t = ["Controls - Spike 2 emulator", "[rig 2: PAD-9] godzilla_le - Stern Spike 2 emulator",
         "PRESS F TO LAUNCH THE BALL - godzilla_le - Stern Spike 2 emulator",
         "godzilla_le [display 2] - Stern Spike 2 emulator", "godzilla_le - virtual playfield"]
    assert EW.pick(t, EW.GAME_END) == t[2] and EW.pick(t, EW.FIELD_END) == t[4]
    assert EW.pick(t[:2], EW.GAME_END) == t[1] and EW.pick(t[3:], EW.GAME_END) is None


def test_a_try_it_that_fails_is_said_in_the_panel(tmp_path, preview_on, monkeypatch):
    with web_app(tmp_path, mfr="stern") as w:
        _godzilla(tmp_path, w)
        tab = tab_of(w)
        assert _wait(w, lambda: (w.state("modes").get("bot") or {}).get("offer"))
        monkeypatch.setattr(tab, "_running_fn", lambda: False)
        monkeypatch.setattr(tab, "on_try", lambda: tab._tryit.update(state="failed", reason="no card is picked."))
        assert w.call("modes.bot_start", 20, "average")
        assert _wait(w, lambda: w.state("modes")["bot"]["state"] == "failed")
        assert "no card is picked." in w.state("modes")["bot"]["text"]
        assert list(w.chips().values()) == ["failed"]


# ---------------------------------------------------------------- the helper itself
def test_the_log_tail_takes_only_starts_ends_and_refusals(tmp_path):
    p = tmp_path / "mode.log"
    p.write_text("    10 [OLD] START (x): player 1\n")
    tail = modebot.LogTail(str(p))
    assert tail.lines() == []
    with open(p, "a") as f:
        f.write("  1200 [CAN DO] START (test trigger): player 1\n  1300 [CAN DO] +1000\n  9000 [CAN DO] END (a bl")
    assert tail.lines() == [[1200, "CAN DO", "START (test trigger): player 1"]]
    with open(p, "a") as f:
        f.write("ock): 1 scores, total 1000\n")
    assert tail.lines() == [[9000, "CAN DO", "END (a block): 1 scores, total 1000"]]
    p.write_text("5 [CAN DO] not started: no game\n")       # a new run's log
    assert tail.lines() == [[5, "CAN DO", "not started: no game"]]


def test_the_helper_keeps_a_game_going_and_flies_what_it_is_told(gz_tables):
    lines, said = [], []
    d, clock, game = driver(gz_tables, lines)
    bot = modebot.Bot(d, say=said.append)

    def until(what, secs=60):
        end = clock.t + secs
        while not what():
            assert clock.t < end, said[-5:]
            bot.tick()
            d.pump(0.05)
    route = sorted(d.table.r.routes)[0]
    bot.command("can " + json.dumps([route, "No such shot"]))
    assert list(said[-1]["can"]) == [route]
    bot.command("play 1")
    until(lambda: bot.ball == "rest")
    for cmd in ("shoot " + route, "soft"):
        bot.command(cmd)
        with pytest.raises(ValueError):
            bot.command("soft")                             # one at a time
        until(lambda: any("done" in s for s in said))
        done = [s for s in said if "done" in s][-1]
        assert done["done"] == cmd.split()[0] and done["ball"] == "rest"
        said.clear()
        until(lambda: bot.ball == "rest")
    left = game.left
    bot.command("drain")
    until(lambda: any(s.get("done") == "drain" for s in said))
    until(lambda: bot.ball == "rest")                       # the next ball came and was plunged
    assert game.left == left - 1
    with pytest.raises(ValueError):
        bot.command("start ../../etc")


def test_the_helper_goes_by_the_games_word_on_whether_a_game_is_on(gz_tables, tmp_path):
    log = tmp_path / "mode.log"
    log.write_text("    4483 [mode] game: in_game 0, player 1, player 1 score not 0 (first look)\n")
    said = []
    d, clock, _game = driver(gz_tables, [])
    pressed = []
    d.start = lambda: pressed.append(clock.t)
    bot = modebot.Bot(d, tail=modebot.LogTail(str(log)), say=said.append)
    bot.command("play 1")
    for _i in range(1200):                                  # a minute: balls may move, but there is no game yet
        bot.tick()
        d.pump(0.05)
    assert pressed and bot.ball == "none" and not any(s.get("ball") == "rest" for s in said)
    with open(log, "a") as f:
        f.write("    9000 [mode] game: in_game 0 -> 1, player 1 -> 1, player 1 score not 0 -> 0\n")
    n = len(pressed)
    for _i in range(1200):
        bot._log_at = 0.0
        bot.tick()
        d.pump(0.05)
    assert len(pressed) <= n + 1                            # Start in a game would add a player


@pytest.mark.parametrize("how", ["stopped on the way", "not on the table", "only on the table"])
def test_a_lost_ball_is_found_again(gz_tables, how):
    said = []
    d, _clock, game = driver(gz_tables, [])
    bot = modebot.Bot(d, say=said.append)
    bot.command("play 1")

    def run(n, until):
        for _i in range(n):
            bot.tick()
            d.pump(0.05)
            if until():
                return True
        return False

    assert run(2400, lambda: bot.ball == "rest")
    ball = next(b for b in d.table.balls if b.state == "rest")
    if how == "not on the table":
        d.table.balls.remove(ball)
    else:
        ball.state, ball.rest, ball.track = "play", None, None
        if how == "only on the table":
            d.table._own_drains += 1
            d.table.feed.drain()
    bot.tick()
    assert bot.ball == "play"
    assert run(600, lambda: bot.ball != "play")
    assert bot.ball == "rest"                               # the found one, or the next one the game serves
    run(100, lambda: False)
    assert len(d.table.balls) == 1


def test_a_shot_is_flown_or_pressed_by_its_name():
    routes = {"right ramp": {}, "left ramp": {}, "ramp left": {}}
    can = shotmap.place(["Right ramp", "Maser target", "Action button", "No such lane", "Pool", "Gone"], routes,
                        {"MASER_TARGET", "ACTION_BUTTON", "POOL_3"}, {"pool": "POOL_3", "gone": "NOT_ON_THIS_ONE"})
    assert can == {"Right ramp": {"fly": "right ramp"}, "Maser target": {"fly": "maser_target"},
                   "Action button": {"press": "action_button"}, "Pool": {"fly": "POOL_3"}}


def test_a_button_is_never_missed_and_never_hit_by_accident():
    can = ["Left ramp", "Action button", "Right ramp"]
    brain = MB.Brain(mode_a(), BS.Sim(mode_a()), can, "beginner", seed=1)
    assert {brain.roll("Action button") for _i in range(50)} == {("hit", "Action button")}
    assert "Action button" not in {brain.roll("Left ramp")[1] for _i in range(300)}


def test_only_a_shots_own_blocks_show_that_it_counted():
    p = BM.normalize({"name": "X", "seconds": 30, "vars": [], "timers": [{"name": "t"}], "scripts": [
        START, shot("Left ramp", {"op": "score", "points": num(1)}),
        {"hat": {"kind": "every", "seconds": 1, "when": "running"}, "do": [{"op": "score", "points": num(1)}]}]})
    assert MR.played_ids(p) == {0, 1, 2, 3}          # the start shot's hat and block and the ramp's, not the clock's


def test_which_makers_it_is_offered_for():
    from types import SimpleNamespace as N
    assert MB.offered(N(key="stern", _era="spike2")) and MB.offered(N(key="stern", _era="spike3"))
    assert all(MB.offered(N(key=k)) for k in ("jjp", "spooky", "bof", "pb", "ap", "dp"))      # PAD-2579
    assert not MB.offered(N(key="williams")) and not MB.offered(None)
