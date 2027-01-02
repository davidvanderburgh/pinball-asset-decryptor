"""PAD-2803: a game's video is filmed at 4x (Spike 3: 2x) on every maker's rig, or at the speed the PC keeps up with
(tools/spike2_emu/clipcap.py DrawnPace, tools/replay/xdamage.py, tools/jjp_emu/jjpaudiocap.py, the four replay runners)."""
import io
import os
import shutil
import struct
import subprocess
import sys
import types
import wave

import pytest

TOOLS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools")
for d in ("spike2_emu", "replay", "jjp_emu"):
    sys.path.insert(0, os.path.join(TOOLS, d))

import clipcap  # noqa: E402
import jjpaudiocap  # noqa: E402
import replayclock  # noqa: E402
import xdamage  # noqa: E402
from pinball_decryptor.webui.emulate_jjp_replay import JJPReplayMixin  # noqa: E402

RUNNERS = ("replay/replayrun.sh", "spooky_emu/spkreplayrun.sh", "jjp_emu/jjpreplayrun.sh", "spike3_emu/s3replay.sh")


def _read(name):
    with open(os.path.join(TOOLS, *name.split("/")), encoding="utf-8") as f:
        return f.read()


# ---- whether the game keeps up ----------------------------------------------------------------
class Game:
    """A game that draws: *rate* pictures a second of its own time."""

    def __init__(self, monkeypatch):
        self.t, self.n, self.gap = 100.0, 0.0, 0
        monkeypatch.setattr(clipcap.time, "monotonic", lambda: self.t)
        self.pace = clipcap.DrawnPace(lambda: int(self.n), lambda: self.gap)

    def play(self, secs, rate, speed=1.0):
        self.t += secs / speed
        self.n += secs * rate

    def learn(self, *rates):
        said = []
        for r in rates:
            self.play(3.01, r)
            said.append(self.pace.learn())
        return said

    def judge(self, speed, rates, inside=False, grabbed=None):
        said, took = [], 0
        for r in rates:
            self.play(3.01, r, speed)
            took += int(3.01 * (grabbed or 0))
            said.append(self.pace.behind(speed, inside, took if grabbed else None))
        return said


@pytest.fixture
def game(monkeypatch):
    return Game(monkeypatch)


def test_normal_speed_is_known_once_the_game_moves_and_has_settled(game):
    assert game.learn(1.7) == [False]           # still coming out of the fast part
    assert game.pace.base is None
    assert game.learn(20, 30, 30) == [False, False, True]
    assert game.pace.base == pytest.approx(30, abs=0.5)


def test_a_screen_that_hardly_moves_is_nothing_to_measure_by(game):
    assert game.learn(1, 2, 0, 1) == [False] * 4
    assert game.pace.base is None               # the recorder then films at normal speed


def test_a_game_that_draws_as_much_keeps_up(game):
    game.learn(30, 30)
    assert game.judge(4, [30, 29, 28, 30]) == [False] * 4
    assert game.pace.kept


def test_a_game_that_always_drew_few_pictures_keeps_up_with_as_few(game):
    game.learn(15, 15)
    assert not any(game.judge(4, [15, 14, 15, 15]))


def test_a_game_that_draws_more_than_a_video_shows_may_draw_less(game):
    game.learn(200, 200)
    assert not any(game.judge(4, [41, 35, 44]))


def test_a_game_starved_of_time_is_behind_at_the_first_look(game):
    game.learn(30, 30)                          # Predator at 4x without a graphics card: 0.7
    assert game.judge(4, [0.7]) == [True]
    assert not game.pace.kept


def test_a_little_behind_takes_two_looks_before_the_part_and_twenty_seconds_in_it(game):
    game.learn(30, 30)
    assert game.judge(4, [22, 22]) == [False, True]
    game.pace.film(True)
    said = game.judge(4, [22] * 7, inside=True)
    assert said[:6] == [False] * 6 and said[6]


def test_a_lull_in_the_part_does_not_end_it(game):
    game.learn(30, 30)
    assert not any(game.judge(4, [30, 30, 30, 5, 30, 30, 30, 30], inside=True))


def test_the_first_look_after_slowing_down_is_not_counted(game):
    game.learn(30, 30)
    game.pace.film(True)
    game.pace.rest = True
    assert game.judge(2, [3, 30, 30]) == [None, False, False]


def test_switches_looked_at_too_seldom_are_behind(game):
    game.learn(30, 30)
    game.gap = 400
    assert game.judge(4, [30, 30]) == [False, True]


def test_pictures_not_taken_off_the_screen_in_time_are_behind(game):
    game.learn(60, 60)
    assert game.judge(4, [60] * 7, True, grabbed=24)[-1]


def test_enough_pictures_taken_off_the_screen_keeps_up(game):
    game.learn(60, 60)
    assert not any(game.judge(4, [60] * 7, True, grabbed=30))


def test_a_display_that_went_away_keeps_the_last_count(game):
    game.learn(30, 30)

    def gone():
        raise OSError("gone")
    game.pace.count = gone
    assert game.judge(4, [0]) == [True]


# ---- what is taken off the screen --------------------------------------------------------------
@pytest.mark.parametrize("speed, rate, stretched", [(1.0, "30", False), (2.0, "60", True), (4.0, "120", True)])
def test_the_screen_is_looked_at_as_often_as_the_game_goes_faster(monkeypatch, tmp_path, speed, rate, stretched):
    ran = []

    def popen(cmd, **kw):
        ran.append(cmd)
        return types.SimpleNamespace(stdout=iter(["frame=12\n", "out_time_us=400000\n"]), poll=lambda: None)
    monkeypatch.setattr(clipcap.subprocess, "Popen", popen)
    monkeypatch.setattr(clipcap.time, "monotonic", lambda: 50.0)
    s = clipcap.X11Screen(":7", (1280, 720), str(tmp_path), speed=speed)
    s.start()
    cmd = ran[0]
    assert cmd[cmd.index("-framerate") + 1] == rate
    assert ("setpts=PTS*%g" % speed in cmd[cmd.index("-vf") + 1]) == stretched
    assert s.t0 == pytest.approx(50.0 - 0.4 / speed)


def test_a_drawing_is_counted_and_an_error_of_the_display_is_not():
    d = xdamage.Damage.__new__(xdamage.Damage)
    d.buf, d.event = b"", 91
    drawn, other = bytes([91]) + bytes(31), bytes([12]) + bytes(31)
    assert not d.events(drawn[:20])             # half an event
    assert d.events(drawn[20:] + other)
    assert not d.events(other)
    with pytest.raises(OSError):
        d.events(bytes([0, 3]) + bytes(30))


# ---- the sound ---------------------------------------------------------------------------------
def _drain(monkeypatch, speed, secs=4):
    now = [0.0]
    monkeypatch.setattr(jjpaudiocap.time, "time", lambda: now[0])
    monkeypatch.setattr(jjpaudiocap.time, "sleep", lambda s: now.__setitem__(0, now[0] + s))
    pcm = struct.pack("<h", 1200) * (8000 * secs)
    path = io.BytesIO()
    w = wave.open(path, "wb")
    w.setnchannels(1), w.setsampwidth(2), w.setframerate(8000)
    keep = types.SimpleNamespace(write=w.writeframesraw)
    jjpaudiocap.stream(io.BytesIO(pcm), io.StringIO(), [], 0.1, (1, 1, 8000, 16), keep, speed and (lambda: speed(now[0])))
    w.close()
    return now[0], len(path.getvalue()) - 44 == len(pcm)


def test_sound_is_taken_as_fast_as_the_game_runs(monkeypatch):
    assert _drain(monkeypatch, None) == (pytest.approx(4.0, abs=0.11), True)
    assert _drain(monkeypatch, lambda t: 4.0) == (pytest.approx(1.0, abs=0.11), True)
    assert _drain(monkeypatch, lambda t: 1.0 if t < 1 else 2.0) == (pytest.approx(2.5, abs=0.11), True)


def test_a_held_game_or_one_without_a_clock_yet_is_drained_at_its_own_speed(tmp_path):
    path = str(tmp_path / "padspeed")
    replayclock.make(path)
    say = jjpaudiocap.game_speed(path)
    assert say() == 1.0
    with open(path, "r+b") as f:
        f.seek(8)
        f.write(struct.pack("<I", 4000))
    assert say() == 4.0


def test_alice_s_sound_is_caught_for_a_video():
    sh = _read("dp_emu/run_aaiw.sh")
    clip = sh[sh.index('elif [ -n "${PAD_CLIP:-}" ]'):]
    assert "clip_sound sdl" in clip and "SDL_DISKAUDIODELAY=0" in clip


# ---- the runs ----------------------------------------------------------------------------------
@pytest.mark.parametrize("name", RUNNERS)
def test_every_runner_films_fast_and_starts_over_slowly_when_the_pc_fell_behind(name):
    sh = _read(name)
    speed = 2 if "spike3" in name else 4        # Spike 3's clips start too slowly for 4x
    assert '--speed "${PAD_CLIP_SPEED:-%d}" --block ' % speed in sh
    assert '[ "${PAD_CLIP_SPEED:-%d}" != 1 ]' % speed in sh
    assert '[ "${CRC:-0}" = %d ]' % clipcap.BEHIND in sh
    assert "making the video again at normal speed" in sh
    assert "PAD_CLIP_SPEED=1 " in sh


def test_the_feeder_stops_easing_while_a_video_is_recorded():
    class Block:
        k = want = 1.0

        def request(self, k):
            self.k = self.want = k

        def asked(self):
            return self.want

        def speed(self):
            return self.k

        def gap(self):
            return 400                          # a game far behind
    now = [0.0]
    b = Block()
    p = replayclock.Pace(b, lambda: 0, clock=lambda: now[0], say=lambda t: None)
    p.order("speed", 4.0)
    for _ in range(50):
        now[0] += 0.5
        p.step()
    assert b.k < 4
    p.order("steady")
    for _ in range(50):
        now[0] += 0.5
        p.step()
    assert b.k == 4


def test_the_jjp_page_shows_the_start_over():
    said = []
    tab = JJPReplayMixin.__new__(JJPReplayMixin)
    tab._log, tab._post = said.append, lambda f: f()
    tab._clip_again = lambda: said.append("again")
    lines = [b"jjpreplayrun: this PC did not keep up; making the video again at normal speed\n", b"rig up\n"]
    tab._mr_drain(types.SimpleNamespace(stdout=io.BytesIO(b"".join(lines))))
    assert said.count("again") == 1


@pytest.mark.parametrize("speed, fell, kept, film", [
    (4.0, False, True, 4.0), (2.0, True, True, 2.0), (1.0, True, False, 1.0),
    (4.0, False, False, 2.0),                   # the part is right at the start: not seen yet
    (2.0, True, False, 1.0)])                   # it fell behind at 4x and has not been seen to recover
def test_the_part_is_filmed_at_a_speed_the_game_was_seen_to_hold(speed, fell, kept, film):
    assert clipcap.sure_speed(speed, fell, kept) == film


# ---- a Godot game goes on while its sound waits (soundturn.c) ------------------------------------
REPLAY = os.path.join(TOOLS, "replay")
linux = pytest.mark.skipif(sys.platform != "linux", reason="a rig's own shell and libraries")


@linux
@pytest.mark.parametrize("env, loaded", [({"PAD_CLIP": "1:2"}, True), ({"SPK_CLIP": "1:2"}, True), ({}, False),
                                         ({"PAD_CLIP": "1:2", "CLOCK_IN": "/in"}, False)])
def test_the_sound_s_helper_is_loaded_only_while_filming(tmp_path, env, loaded):
    r = subprocess.run(["bash", "-c", '. "$1/clock.sh"; replay_clock "$2" game >/dev/null; echo "$CLOCK_SO"', "-", REPLAY,
                        str(tmp_path)], env={"PATH": os.environ["PATH"], "PAD_REPLAY_CLOCK": "1", **env},
                       capture_output=True, text=True, check=True)
    assert "padspeed.so" in r.stdout
    assert ("soundturn.so" in r.stdout) == (tmp_path / "soundturn.so").exists() == loaded


@linux
@pytest.mark.skipif(not shutil.which("gcc"), reason="needs gcc")
def test_another_thread_gets_the_lock_a_waiting_sound_thread_keeps_taking(tmp_path):
    (tmp_path / "t.c").write_text("""
#include <pthread.h>
#include <stdio.h>
#include <time.h>
#include <unistd.h>
static pthread_mutex_t m = PTHREAD_MUTEX_INITIALIZER;
static int p[2];
static void *sound(void *a) { static char b[4096]; for (;;) { pthread_mutex_lock(&m); write(p[1], b, 4096);
    pthread_mutex_unlock(&m); } return a; }
static void *ear(void *a) { static char b[4096]; for (;;) { usleep(5000); read(p[0], b, 4096); } return a; }
int main(void) {
    pthread_t t; struct timespec a, b; int i;
    pipe(p); pthread_create(&t, 0, ear, 0); pthread_create(&t, 0, sound, 0); usleep(300000);
    clock_gettime(CLOCK_MONOTONIC, &a);
    for (i = 0; i < 20; i++) { pthread_mutex_lock(&m); pthread_mutex_unlock(&m); usleep(1000); }
    clock_gettime(CLOCK_MONOTONIC, &b);
    printf("%ld\\n", (b.tv_sec - a.tv_sec) * 1000 + (b.tv_nsec - a.tv_nsec) / 1000000);
    return 0;
}""")
    exe = tmp_path / "t"
    subprocess.run(["gcc", "-O1", "-w", "-o", str(exe), str(tmp_path / "t.c"), "-lpthread"], check=True)
    r = subprocess.run([str(exe)], env={"LD_PRELOAD": os.path.join(REPLAY, "soundturn_x86_64.so")}, capture_output=True,
                       text=True, timeout=30, check=True)
    assert int(r.stdout) < 1500 and not r.stderr     # 20 turns; at most a few writes of 5 ms before each
