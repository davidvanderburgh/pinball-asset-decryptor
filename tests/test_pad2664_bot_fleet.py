"""PAD-2664: the bot shares its plays between several hidden games."""
import json
import os
import socket
import subprocess
import sys
import threading
import time
from types import SimpleNamespace as N

import pytest

if os.path.dirname(os.path.abspath(__file__)) not in sys.path:
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_pad2554_mode_bot as T  # noqa: E402
from test_pad2554_mode_bot import CAN, helpers_end, mode_a, quick  # noqa: E402,F401

from pinball_decryptor.core import mode_bot as MB  # noqa: E402
from pinball_decryptor.core import mode_bot_fleet as MF  # noqa: E402
from pinball_decryptor.core import mode_bot_run as MR  # noqa: E402
from pinball_decryptor.core import rigslot  # noqa: E402

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RIG = os.path.join(REPO, "tools", "bot_rig.sh")


# ---------------------------------------------------------------- how many
@pytest.mark.parametrize("cost,cores,free,plays,busy,games", [
    ((2.25, 2.4), 10, 28, 20, 0, 4),
    ((2.25, 2.4), 4, 28, 20, 0, 1),         # a small PC: one, as before
    ((2.25, 2.4), 7, 64, 20, 0, 1),
    ((2.25, 2.4), 16, 9, 20, 0, 2),         # the memory decides
    ((2.25, 2.4), 16, 5, 20, 0, 1),
    ((2.25, 2.4), 10, 28, 2, 0, 2),         # no more games than plays
    ((2.25, 2.4), 10, 28, 20, 2, 2),        # two games of others run already
    ((2.25, 2.4), 64, 256, 200, 0, 1 + rigslot.SLOTS_MAX),
    (None, 64, 256, 20, 0, 1),              # a maker nobody measured
])
def test_as_many_games_as_the_computer_carries(cost, cores, free, plays, busy, games):
    assert MF.games_for(cost, cores, free, plays, busy) == games


@pytest.mark.parametrize("idle,games", [(14, 4), (6, 3), (0, 2), (None, 4)])
def test_a_pc_with_other_work_gets_fewer_games(idle, games):
    assert MF.games_for((2.25, 2.4), 10, 28, 20, 0, idle) == games
    assert MF.games_for((2.25, 2.4), 4, 28, 20, 0, idle) == 1


@pytest.mark.skipif(sys.platform != "win32", reason="asked of Windows")
def test_the_idle_processors_of_this_pc():
    assert 0 <= MF.idle_cores(0.2) <= os.cpu_count() + 1


def test_a_game_that_falls_behind_beside_others_is_slowed_until_it_keeps_up():
    said, h = [], MR.Hands.__new__(MR.Hands)
    h.told_speed, h.speed, h.tell, h.shared = None, lambda: 4.0, said.append, lambda: True

    def minute(loops):
        h._keep_up(loops)
        h._tell_speed()
    h._tell_speed()
    minute(2400)                            # two thirds of its rounds: as one game alone does on a busy PC
    minute(1170)
    minute(1000)                            # half of this minute was still at the old speed
    minute(2300)
    minute(3500)
    assert said == ["speed 4.0", "speed 2.0", "speed 3.0"]
    minute(0), minute(300), minute(3500), minute(100)
    assert said[-1] == "speed 1.0"          # never slower than the machine itself
    h.shared, h.held = lambda: False, 99.0
    minute(500), minute(500)
    assert said[-1] == "speed 4.0"          # a game alone plays as it always has


def test_the_log_says_how_often_the_game_went_round(tmp_path):
    from tools.modebot_core import LogTail
    p = tmp_path / "mode.log"
    p.write_text("")
    tail = LogTail(str(p))
    p.write_text("  120022 [pad] frames: the game built 478 of 2037 frame(s) in the last minute (7.9 a second)\n")
    assert tail.lines() == [] and tail.loops == 2037


def test_what_the_room_command_says():
    assert MF.room_of("wsl: a warning\nroom 10 28672\n") == (10, 28.0)
    assert MF.room_of("") == (0, 0.0) and MF.games_for((1, 1), *MF.room_of(""), 20) == 1


# ---------------------------------------------------------------- the plays shared out
def test_every_play_is_handed_out_once_and_a_lost_one_again():
    n = MR.Numbers(3)
    assert [n.take(), n.take()] == [1, 2]
    n.back(1)
    n.done(2)
    assert [n.take(), n.take(), n.take()] == [1, 3, 0]      # 0: the last ones may come back
    assert n.all_out() and not n.over()
    n.done(1), n.done(3)
    assert n.take() is None and n.over()


def test_a_play_that_waits_for_its_ball_goes_to_a_game_that_is_free():
    n, looks = MR.Numbers(1), []

    class Slow:
        ball, pace = "none", 99.0

        def until(self, what, *_a, **_k):
            assert not what()                   # the ball is on its way, and nobody else is free yet
            assert free.take(ready=True) == 0   # now another game is
            return what()

        def look(self):
            looks.append(free.take())           # that game takes the play over, and plays it
            free.done(looks[-1])
    free, slow = n, MR.Player.__new__(MR.Player)
    slow.h, slow.report, slow.tell = Slow(), N(wanted=1, add=lambda p: pytest.fail("played twice")), lambda *_a: None
    slow.play = lambda k: slow._on_flipper(k)
    slow.run(n)
    assert looks == [1] and n.over()


def test_the_report_is_in_the_order_of_the_plays():
    rep = MB.Report(mode_a(), {n: n for n in CAN}, "average", 3)
    for i in (3, 1, 2):
        p = MB.Play(i)
        p.how = "time"
        rep.add(p)
    assert [r["n"] for r in rep.state()["rows"]] == [1, 2, 3]


# ---------------------------------------------------------------- the commands
def test_the_games_own_settings_win_in_a_command():
    argv = ["wsl.exe", "-u", "root", "env", "PAD_SLOT=1", "PAD_CARD=/a b", "bash", "/x/watch.sh", "20", "PAD_SLOT=9"]
    assert MF.with_env(argv, ["PAD_SLOT=3", "PAD_AUDIO=0"]) == [
        "wsl.exe", "-u", "root", "env", "PAD_CARD=/a b", "PAD_SLOT=3", "PAD_AUDIO=0", "bash", "/x/watch.sh", "20", "PAD_SLOT=9"]
    assert MF.with_env(["wsl.exe", "bash", "s.sh"], ["A=1"]) == ["wsl.exe", "env", "A=1", "bash", "s.sh"]
    assert MF.on_leash(["wsl.exe", "env", "A=1", "bash", "/x/killgame.sh"], "/y/bot_rig.sh") == [
        "wsl.exe", "env", "A=1", "bash", "/y/bot_rig.sh", "leash", "/x/killgame.sh"]


# ---------------------------------------------------------------- whole games, on stand-ins
class Leash:
    def __init__(self, game):
        self.game, self.stdin = game, self

    def close(self):
        self.game.stop()

    def wait(self, _t=None):
        return 0


class Launcher:
    def __init__(self):
        self.rc, self.over = None, threading.Event()
        self.stdout = iter(())

    def stop(self):
        self.rc = 0
        self.over.set()

    def poll(self):
        return self.rc

    def wait(self, t=None):
        if not self.over.wait(t):
            raise subprocess.TimeoutExpired("game", t)
        return self.rc

    kill = stop


@pytest.fixture
def desk(monkeypatch, tmp_path, quick):     # noqa: F811
    """A fleet of extra games on stand-ins: ``desk.go(extras)`` starts them, ``desk.first()`` is the first game."""
    monkeypatch.setattr(rigslot, "board_dir", lambda: str(tmp_path))
    program, d = mode_a(), N(stop=False, said=[], extras=[], games={}, told=[])
    names = ([v["name"] for v in program["vars"]], [])
    monkeypatch.setattr(MF.Extra, "live", lambda self, slug: dict(self.fake_live).get(slug))
    monkeypatch.setattr(MF.Extra, "_watch", lambda self: None)

    def extra(number):
        live = {}

        def popen(cmd, **_k):
            if "leash" in cmd:
                return Leash(d.games[number])
            if cmd[0] == "launch":
                return d.games[number]
            fake = T.FakeHelper(program, "m", live)
            fake._tell()
            return fake
        d.games[number] = Launcher()
        r = MF.Recipe(*[(lambda n, e, w=w: [w, "bash", w + ".sh"]) for w in ("launch", "watch", "bot", "stop")], stays=True)
        r.leash = "bot_rig.sh"
        e = MF.Extra(d.fleet, r, number, "average", popen, lambda *_a, **_k: N(returncode=0, stdout=b""))
        e.fake_live = live
        d.extras.append(e)
        return e

    def go(plays, extras):
        d.fleet = MF.Fleet(plays, CAN, lambda: d.stop, d.said.append)
        for i in range(extras):
            assert d.fleet.add(extra(2 + i))
        live = {}
        fake = T.FakeHelper(program, "m", live)
        fake._tell()
        d.hands = MR.Hands(fake, lambda: d.stop)
        d.hands.begin(CAN)
        d.rep = MB.Report(program, d.hands.can, "average", plays)
        brain = MB.Brain(program, T.BS.Sim(program), d.hands.can, "average", seed=5)
        d.fleet.begin(("m", names, program["name"], (), {}), d.rep, program, d.told.append)
        d.player = MR.Player(d.hands, brain, d.rep, lambda: live["m"], "m", program["name"], names, seed=5)

    def until(what, secs=30):
        end = time.monotonic() + secs
        while not what() and time.monotonic() < end:
            time.sleep(0.01)
        assert what()
    d.go, d.until = go, until
    yield d
    d.stop = True
    if hasattr(d, "fleet"):
        d.fleet.close(20)


def test_the_plays_of_all_games_are_one_report(desk, tmp_path):
    desk.go(30, 2)
    desk.until(lambda: desk.fleet.playing() == 2)
    desk.player.run(desk.fleet.numbers)
    desk.fleet.close(20)
    assert [p.n for p in desk.rep.plays] == list(range(1, 31))
    assert not desk.fleet.alive() and all(g.rc == 0 for g in desk.games.values())       # stopped,
    assert not [f for f in os.listdir(tmp_path) if f.endswith(".lock")]                 # and their rigs given back
    assert any("plays too" in s for s in desk.said)


def test_a_game_that_dies_gives_its_play_to_the_others(desk):
    desk.go(200, 2)
    desk.until(lambda: desk.fleet.playing() == 2)
    desk.games[2].rc = 139                                                              # it crashed
    desk.until(lambda: not desk.extras[0].helps())
    desk.player.run(desk.fleet.numbers)
    assert [p.n for p in desk.rep.plays] == list(range(1, 201))
    assert any("game 2 is out" in s and "ended" in s for s in desk.said)


def test_the_others_play_on_when_the_first_game_is_lost(desk):
    desk.go(12, 1)
    assert desk.fleet.rest()
    assert [p.n for p in desk.rep.plays] == list(range(1, 13))


def test_nobody_left_to_play_on_is_said(desk):
    desk.go(12, 0)
    assert not desk.fleet.rest()


def test_stop_ends_every_game(desk, tmp_path):
    desk.go(200, 2)
    desk.until(lambda: desk.fleet.playing() == 2)
    desk.stop = True
    with pytest.raises(MR.Stopped):
        desk.player.run(desk.fleet.numbers)
    desk.fleet.close(20)
    assert not desk.fleet.alive() and all(g.rc == 0 for g in desk.games.values())
    assert not [f for f in os.listdir(tmp_path) if f.endswith(".lock")]


def test_a_game_that_no_longer_hears_the_stop_is_dead_not_given_up(quick, monkeypatch):     # noqa: F811
    monkeypatch.setattr(T.FakeHelper, "_end", lambda self, why: None)      # it never logs an end
    monkeypatch.setattr(T.FakeHelper, "_lines", T.FakeHelper._lines)
    fake, pl, rep = T.player(mode_a(), 1)
    del fake
    with pytest.raises(MR.BotError, match="does not answer"):
        pl.run()
    assert not rep.plays


# ---------------------------------------------------------------- the rigs
def test_a_borrowed_rig_is_a_free_one_and_this_apps_own_stays(monkeypatch, tmp_path):
    monkeypatch.setattr(rigslot, "board_dir", lambda: str(tmp_path))
    mine = rigslot.slot()
    (tmp_path / "slot-1.lock").write_text(json.dumps({"slot": 1, "who": "PAD-1", "what": "x", "taken": 1}))
    (tmp_path / "slot-2.run").write_text("")
    a = rigslot.borrow("me-bot", "a test", but=(3,))
    b = rigslot.borrow("me-bot", "a test", but=(3,))
    assert a == 4 and b == 5 and rigslot.slot() == mine
    assert rigslot.running() == 1 and rigslot.running(but=(2,)) == 0
    rigslot.give_back(a, "someone")
    assert (tmp_path / "slot-4.lock").exists()
    rigslot.give_back(a, "me-bot")
    assert not (tmp_path / "slot-4.lock").exists() and (tmp_path / "slot-1.lock").exists()


def test_other_makers_rigs_are_counted_by_themselves(monkeypatch, tmp_path):
    monkeypatch.setattr(rigslot, "board_dir", lambda: str(tmp_path))
    assert rigslot.borrow("me-bot", "x", kinds=("pb",)) == 1 and (tmp_path / "pb-1.lock").exists()
    assert rigslot.borrow("me-bot", "x", kinds=("pb",)) == 2
    assert rigslot.borrow("me-bot", "x") == 1


# ---------------------------------------------------------------- the Linux side
@pytest.mark.skipif(sys.platform != "linux", reason="Linux shell")
def test_the_leash_stops_the_game_when_the_app_dies(tmp_path):
    """The stop script says a lot, to an app that is gone: it must not die of that halfway."""
    stop = tmp_path / "stop.sh"
    stop.write_text("for i in $(seq 200); do echo line $i; done\nsleep 0.2\necho gone\ntouch '%s'\n" % (tmp_path / "stopped"))
    p = subprocess.Popen(["bash", RIG, "leash", str(stop)], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    time.sleep(0.3)
    assert p.poll() is None and not (tmp_path / "stopped").exists()
    p.stdout.close()
    p.stdin.close()
    p.wait(20)
    assert (tmp_path / "stopped").exists()


@pytest.mark.skipif(sys.platform != "linux", reason="Linux shell")
def test_the_room_of_this_linux():
    cores, free = MF.room_of(subprocess.run(["bash", RIG, "room"], capture_output=True, text=True).stdout)
    assert cores >= 1 and free > 0
    with socket.socket() as s:                      # the game that is up holds a port the next one would need
        s.bind(("127.0.0.1", 0))
        s.listen()
        port = str(s.getsockname()[1])
        assert "room 0 0" in subprocess.run(["bash", RIG, "room", port], capture_output=True, text=True).stdout
    assert "room 0 0" not in subprocess.run(["bash", RIG, "room", port], capture_output=True, text=True).stdout


@pytest.mark.skipif(sys.platform != "linux", reason="Linux shell")
def test_a_spike_3_rig_used_before_starts_without_its_old_controls(tmp_path):
    """The helper took the last run's switch file for the new game's: that game never saw a press."""
    for f in ("slot2/data.up/nv/set", "slot3/data.up/nv/old", "slot3/nodesw", "slot3/speed", "slot3/switches.json",
              "slot3/balls.json", "slot3/bridge.log", "slot2/nodesw"):
        (tmp_path / f).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / f).write_text("x")
    env = dict(os.environ, PAD_S3_ROOT=str(tmp_path))
    assert subprocess.run(["bash", RIG, "settings3", "2", "3"], env=env).returncode == 0
    assert sorted(os.listdir(tmp_path / "slot3")) == ["bridge.log", "data.up"]
    assert os.listdir(tmp_path / "slot3" / "data.up" / "nv") == ["set"] and (tmp_path / "slot2" / "nodesw").exists()
    assert subprocess.run(["bash", RIG, "settings3", "2", "4"], env=env).returncode == 0      # a rig never used


@pytest.mark.skipif(sys.platform != "linux", reason="reads /proc")
def test_the_helper_knows_its_own_rigs_game(monkeypatch, tmp_path):
    here = os.path.join(REPO, "tools", "spike2_emu")
    monkeypatch.syspath_prepend(here)
    import padpath
    import pausekeep
    root = str(tmp_path / "padslots" / "4" / "root")
    monkeypatch.setattr(padpath, "root", lambda: root)
    monkeypatch.setattr(pausekeep, "game_pids", lambda: [])
    assert not T.modebot.game_up()
    p = subprocess.Popen(["bash", "-s", root + "0", "x"], stdin=subprocess.PIPE)      # another rig's
    q = None
    try:
        assert not T.modebot.game_up()
        q = subprocess.Popen(["bash", "-s", root, "x"], stdin=subprocess.PIPE)
        end = time.monotonic() + 5
        while not T.modebot.game_up() and time.monotonic() < end:
            time.sleep(0.05)
        assert T.modebot.game_up()
    finally:
        for r in filter(None, (p, q)):
            r.stdin.close()
            r.wait(5)
    assert not T.modebot.game_up()


def test_the_installer_ships_the_script_the_extra_games_need():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(root, "installer", "pinball_decryptor.iss"), encoding="utf-8-sig") as f:
        assert "tools\\bot_rig.sh" in f.read()        # Windows only: elsewhere the bot plays on one game


def test_what_was_borrowed_goes_back_when_the_app_closes(monkeypatch, tmp_path):
    monkeypatch.setenv("PAD_RIG_BOARD", str(tmp_path))
    monkeypatch.setattr(rigslot, "board_dir", lambda: str(tmp_path))
    monkeypatch.setattr(rigslot, "_lent", {})
    n = rigslot.borrow("PAD-1-bot", "a test", kinds=("spooky",))
    assert list(tmp_path.glob("spooky-*.lock"))
    rigslot.give_back_all()
    assert n and not list(tmp_path.glob("spooky-*.lock"))
