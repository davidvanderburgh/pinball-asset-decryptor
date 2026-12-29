"""PAD-2613: the games the bot played, drawn on the playfield picture."""
import json
import os
import sys
from types import SimpleNamespace as N

import pytest

if os.path.dirname(os.path.abspath(__file__)) not in sys.path:
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_pad2554_mode_bot as T  # noqa: E402
from test_autoplay import driver, gz_tables  # noqa: E402,F401
from test_pad2554_mode_bot import CAN, helpers_end, mode_a, mode_b, player, quick  # noqa: E402,F401
from test_webui_modes import _wait, preview_on, web_app  # noqa: E402,F401

from pinball_decryptor.core import block_watch as BW  # noqa: E402
from pinball_decryptor.core import mode_bot as MB  # noqa: E402
from pinball_decryptor.core import mode_bot_run as MR  # noqa: E402
from pinball_decryptor.plugins.stern import block_modes as BM  # noqa: E402
from pinball_decryptor.webui import modes_bot_pages as MP  # noqa: E402

modebot = T.modebot
FIELD = {"size": [313, 710], "at": {n: [40 + 50 * i, 100] for i, n in enumerate(CAN)}}


@pytest.fixture
def flown(monkeypatch):
    """The fake helper says what Spike 2's does: the picture's size, and a path with each shot."""
    do = T.FakeHelper._do

    def more(self, line):
        do(self, line)
        if line.startswith("can "):
            self.out[-1]["field"] = FIELD
        elif self._after and "path" not in self._after:
            self._after["path"] = [[120, 600], FIELD["at"].get(self._after["shot"], [150, 500]), [120, 600]]
    monkeypatch.setattr(T.FakeHelper, "_do", more)


def play_of(steps, how="time", n=1):
    p = MB.Play(n)
    for aim, made, counted in steps:
        p.step(aim, "hit" if made == aim else "stray" if made else "soft", made)["counted"] = counted
    p.how = how
    return p


# ---------------------------------------------------------------- what a play was like
def test_the_finishing_shot_is_the_last_that_counted(quick, flown):
    _f, pl, rep = player(mode_a(), 8, "good")
    pl.run()
    won = [rep.game(p.n) for p in rep.plays if p.finished]
    assert won
    for g in won:
        end = g["steps"][g["finisher"]]
        assert end["made"] == "Maser Cannon" and end["counted"] and g["stuck"] is None
        assert [s["made"] for s in g["steps"] if s["counted"]][-3:] == ["Left ramp", "Right ramp", "Maser Cannon"]
        assert end["path"][1] == FIELD["at"]["Maser Cannon"]
    best = rep.game(rep.state()["best"])
    assert best["how"] == "finished" and best["secs"] == min(g["secs"] for g in won)
    assert rep.game(99) is None


def test_the_stage_nobody_reaches_is_where_it_got_stuck(quick, flown):
    _f, pl, rep = player(mode_b(), 6, "good")
    pl.run()
    games = [rep.game(p.n) for p in rep.plays]
    assert all(g["finisher"] is None for g in games)
    best = next(g for g in games if g["n"] == rep.state()["best"])
    assert best["stuck"]["shot"] == "Maser Cannon" and best["stuck"]["why"] == "never"
    assert best["stuck"]["times"] == sum(s["made"] == "Maser Cannon" for s in best["steps"])


def test_a_rule_that_only_said_no_did_not_count(quick, flown, monkeypatch):
    """The real game counts a rule's own line for each hit of its shot, whatever its If says then."""
    real = T.Game.shot

    def shot(self, name, *a):
        for n, (path, b) in enumerate(BW.block_ids(self.p)):
            if path.endswith("/hat") and b.get("shot") == name:
                self.hits_of[n] = self.hits_of.get(n, 0) + 1
        return real(self, name, *a)
    monkeypatch.setattr(T.Game, "shot", shot)
    _f, pl, rep = player(mode_b(), 4, "good")
    pl.run()
    steps = [s for p in rep.plays for s in p.steps if s["made"] == "Maser Cannon"]
    assert steps and not any(s["counted"] for s in steps)
    assert rep.game(rep.best())["stuck"]["why"] == "never"


def test_what_stuck_means():
    L, R, M = "Left ramp", "Right ramp", "Maser Cannon"
    # aimed at and never hit
    assert play_of([(L, L, True), (R, None, False), (R, L, False)]).stuck() == {"shot": R, "why": "missed", "times": 2}
    # the shots that counted before are shot again once the bot gave the dead one up: it is still the dead one
    assert play_of([(L, L, True), (M, M, False), (L, L, False), (L, L, False)]).stuck() == {"shot": M, "why": "never", "times": 1}
    assert play_of([(L, L, True), (L, L, False), (L, L, False)]).stuck() == {"shot": L, "why": "again", "times": 2}
    assert play_of([(L, L, True), (L, None, False)]).stuck() == {"shot": L, "why": "missed", "times": 1}
    assert play_of([(L, L, True)], "drain").stuck() == {"shot": L, "why": "last", "times": 1}
    assert play_of([]).stuck() is None
    for how in ("finished", "stock", "game", "block"):          # nobody was stuck
        assert play_of([(L, L, False)], how).stuck() is None
    # nothing ends the mode: only a shot that does not count is worth a mark
    assert play_of([(L, L, True), (R, None, False)]).stuck(False) is None
    assert play_of([(L, L, True), (R, R, False)]).stuck(False)["shot"] == R


def test_no_paths_in_what_the_page_gets_after_every_play(quick, flown):
    _f, pl, rep = player(mode_a(), 3)
    pl.run()
    assert "path" not in json.dumps(rep.state()) and "steps" not in json.dumps(rep.state())


def test_a_helper_without_paths_plays_as_before(quick):
    _f, pl, rep = player(mode_a(), 3, "good")
    pl.run()
    assert pl.h.field is None and rep.state()["plays"] == 3
    assert all(s["path"] == [] for s in rep.game(1)["steps"])


def test_nonsense_from_a_helper_is_left_out():
    assert MR.field_of({"field": {"size": [0, 5]}}) is None and MR.field_of({"field": "x"}) is None
    assert MR.field_of({"field": {"size": [3, 5], "at": {"a": [1, 2], "b": ["x", 2]}}})["at"] == {"a": [1, 2]}
    assert MR.path_of({"path": [[1, 2], [1], None, [float("nan"), 1], [3, 4]]}) == [[1, 2], [3, 4]]
    assert len(MR.path_of({"path": [[1, 2]] * 5000})) == MR.PATH_MAX
    assert MR.path_of(None) == MR.path_of({"path": 3}) == []


# ---------------------------------------------------------------- the helper
def test_thinned_paths_keep_their_way():
    line = [(x, 5.0) for x in range(50)]
    assert modebot.thin(line) == [[0, 5], [49, 5]]
    there_and_back = line + line[::-1]
    assert modebot.thin(there_and_back) == [[0, 5], [49, 5], [0, 5]]
    assert modebot.thin([]) == [] and modebot.thin([(1.2, 2.6)]) == [[1, 3]]


def test_the_helper_sends_the_way_the_ball_rolled(gz_tables):
    said = []
    d, clock, _game = driver(gz_tables, [])
    r = d.table.r
    held = {"from": "left", "to": "right", "path": [
        {"at": [150, 400], "hold": {"s": 0.5}}, [80, 200]]}
    r.routes["held shot"] = held
    r.data["picture"] = [313, 710]
    bot = modebot.Bot(d, say=said.append)

    def until(what, secs=60):
        end = clock.t + secs
        while not what():
            assert clock.t < end, said[-5:]
            bot.tick()
            d.pump(0.05)
    names = [n for n in sorted(r.routes) if n != "held shot"][:4] + ["held shot"]
    bot.command("can " + json.dumps(names))
    field = said[-1]["field"]
    assert field["size"] == [313, 710] and set(field["at"]) == set(said[-1]["can"]) == set(names)
    bot.command("play 1")
    for side in ("left", "right"):
        for name in names:
            until(lambda: bot.ball == "rest")
            ball = next(b for b in d.table.balls if b.state == "rest")
            if ball.rest[0] != side:                            # so half of them start with a pass across
                spot = d.table._free_spot(side)
                ball.rest, (ball.x, ball.y) = spot, d.table._spot_xy(spot)
            began = (ball.x, ball.y)
            said.clear()
            bot.command("shoot " + name)
            until(lambda: any("done" in s for s in said))
            path = next(s for s in said if "done" in s)["path"]
            assert abs(path[0][0] - began[0]) <= 1 and abs(path[0][1] - began[1]) <= 1
            x, y = field["at"][name]
            assert near(path, x, y) < 12, (name, path)
            assert near(path, *[80, 200]) < 12 or name != "held shot"      # on after it was held
            assert abs(path[-1][1] - began[1]) < 60                         # back on a flipper
    for cmd in ("soft", "drain"):
        until(lambda: bot.ball == "rest")
        said.clear()
        bot.command(cmd)
        until(lambda: any("done" in s for s in said))
        assert len(next(s for s in said if "done" in s)["path"]) >= 2


def near(path, x, y):
    best = 1e9
    for (ax, ay), (bx, by) in zip(path, path[1:]):
        dx, dy = bx - ax, by - ay
        f = max(0, min(1, ((x - ax) * dx + (y - ay) * dy) / ((dx * dx + dy * dy) or 1)))
        best = min(best, ((x - ax - f * dx) ** 2 + (y - ay - f * dy) ** 2) ** 0.5)
    return best


def test_no_picture_no_field(gz_tables):
    said = []
    d, _clock, _game = driver(gz_tables, [])
    d.table.r.data.pop("picture", None)
    modebot.Bot(d, say=said.append).command("can " + json.dumps(sorted(d.table.r.routes)[:2]))
    assert said[-1]["can"] and "field" not in said[-1]


# ---------------------------------------------------------------- the tab
def test_the_run_the_bot_gave_back_is_not_played_in_while_it_goes_down():
    """Deadpool, on the emulator: Play it again right after a run, whose game was up for a moment more and not "busy"."""
    page, looks, tried, stopped = MP.SternPage.__new__(MP.SternPage), [], [], []
    run = {"watch": {"m": {"program": {}}}}
    tab = N(_tryit={"state": "live", "reason": ""}, _tryit_working=False, _watch_s3=None)
    up = [run]

    def live():
        looks.append(1)
        if stopped and not tried and len(looks) > 6:
            up.clear()
        tab._tryit_live = up[0] if up else None
        return tab._tryit_live

    def on_try():
        tried.append(1)
        up[:] = [{"watch": {"m": {"program": {}}}}]
    tab._tryit_live_now, tab.on_try = live, on_try
    tab._emulate_state, tab._running_fn = lambda: {"busy": False, "up": bool(up)}, lambda: bool(up)
    tab._emu = lambda: N(stop=lambda: stopped.append(1))

    def wait(_job, what, *_a):
        for _i in range(20):
            got = what()
            if got:
                return got
        raise AssertionError("waits forever")
    page.tab, page.has = tab, lambda _j: live()
    bot = N(_bot_ui=lambda f: f(), _bot_wait=wait, _bot_say=lambda *_a, **_k: None, _bot_words=lambda *_a: None)
    page.ready(bot, {"slug": "m"})
    assert not tried                                        # a run of the user's own is played in
    page.give_back()
    page.ready(bot, {"slug": "m"})
    assert stopped == [1] and tried == [1]


@pytest.mark.parametrize("art, drawn", [((313, 710), True), ((626, 1420), True), ((0, 0), False), ((600, 600), False)])
def test_the_page_gets_the_picture_of_the_jobs_own_title(tmp_path, preview_on, monkeypatch, quick, flown, art, drawn):
    with web_app(tmp_path, mfr="stern") as w:
        _proj, slug = T._godzilla(tmp_path, w)
        tab = T.tab_of(w)
        assert _wait(w, lambda: (w.state("modes").get("bot") or {}).get("offer"))
        assert w.call("modes.bot_field") is None and w.call("modes.bot_game", 1) is None
        up, asked = [], []

        class Emu:
            launch_with = None

            def stop(self):
                up.clear()

        def on_try():
            up.append(1)
            tab._watch = BW.Watch({slug: {"program": BM.load(tab.project(), slug), "paths": [], "vars": ["stage"], "timers": []}})
            tab._tryit_live = {"project": tab.project(), "codes": [slug], "watch": tab._watch.modes}
            tab._tryit = {"state": "live", "reason": ""}

        def popen(_cmd, **_k):
            f = T.FakeHelper(BM.load(tab.project(), slug), slug, tab._watch.live)
            f._tell()
            return f

        def picture(profile):
            asked.append(profile)
            return {"art": "data:x" if art[0] else "", "w": art[0], "h": art[1], "why": ""}
        monkeypatch.setattr(tab, "on_try", on_try)
        monkeypatch.setattr(tab, "_running_fn", lambda: bool(up))
        monkeypatch.setattr(tab, "_emu", lambda: Emu())
        monkeypatch.setattr(tab, "_watch_follow", lambda: None)
        monkeypatch.setattr(tab, "_playfield_of", picture)
        tab._bot_popen = popen
        was = tab._shown or tab._profile
        assert was is not None and w.call("modes.bot_start", 2, "good")
        assert _wait(w, lambda: w.state("modes")["bot"]["state"] in ("done", "failed"), 60)
        b = w.state("modes")["bot"]
        assert b["state"] == "done" and b["drawn"], b["text"]
        got = w.call("modes.bot_field")
        assert w.call("modes.bot_field") == got and asked == [was]           # the card is read once
        assert got == (dict(art="data:x", w=313, h=710, at=FIELD["at"]) if drawn else None)
        g = w.call("modes.bot_game", b["report"]["best"])
        assert g["steps"] and all(s["path"] for s in g["steps"])
