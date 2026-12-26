"""PAD-2376: the replay clock, tools/replay/padspeed.c. One source is preloaded
into every maker's game for a replay: its clocks and its timed waits run at the
speed asked for, stand still in a hold, and leave every other program alone.

The checked-in padspeed_x86_64.so is run here for real on tests/padspeed_waits.c,
which times a 400 ms wait of every kind on the wall's clock (read past the shim)
and on the clock the game sees."""
import os
import platform
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
REPLAY = ROOT / "tools" / "replay"
sys.path.insert(0, str(REPLAY))
import replayclock  # noqa: E402

WAITS = ("usleep", "nanosleep", "clock_nanosleep abs", "cond real", "cond mono",
         "cond clockwait", "sem_timedwait", "poll", "select", "epoll", "gettimeofday")

linux = pytest.mark.skipif(
    not sys.platform.startswith("linux") or platform.machine() != "x86_64"
    or not shutil.which("gcc"), reason="runs the x86-64 shim: Linux with gcc")


@pytest.fixture(scope="module")
def waits(tmp_path_factory):
    exe = tmp_path_factory.mktemp("w") / "waitsgame"
    subprocess.run(["gcc", "-O1", "-w", "-o", str(exe), str(ROOT / "tests" / "padspeed_waits.c"),
                    "-lpthread", "-lrt"], check=True)
    return exe


def _env(block, exe="/waitsgame", **more):
    return dict(os.environ, LD_PRELOAD=str(REPLAY / "padspeed_x86_64.so"),
                PAD_SPEED=str(block), PAD_SPEED_EXE=exe, **more)


def _table(text):
    out = {}
    for line in text.splitlines():
        name, wall, _, game = line.rsplit(None, 3) if " game " in line else ("", 0, 0, 0)
        if name:
            out[name.replace(" wall", "").strip()] = (float(wall), float(game))
    return out


def _run(waits, block, **kw):
    r = subprocess.run([str(waits)], env=_env(block, **kw), capture_output=True, text=True,
                       timeout=60)
    assert r.returncode == 0, r.stderr
    return _table(r.stdout)


@linux
@pytest.mark.parametrize("speed", [1, 2, 4])
def test_every_wait_takes_its_time_on_the_games_clock(waits, tmp_path, speed):
    replayclock.make(str(tmp_path / "blk"))
    replayclock.Block(str(tmp_path / "blk")).request(speed)
    got = _run(waits, tmp_path / "blk")
    for name in WAITS:
        wall, game = got[name]
        assert abs(game - 400) < 90, (name, wall, game)
        assert abs(wall - 400 / speed) < 90, (name, wall, game)


@linux
def test_another_program_keeps_real_time(waits, tmp_path):
    replayclock.make(str(tmp_path / "blk"))
    replayclock.Block(str(tmp_path / "blk")).request(4)
    wall, game = _run(waits, tmp_path / "blk", exe="/another")["usleep"]
    assert abs(wall - 400) < 90 and abs(game - 400) < 90


def _held(waits, block, env):
    """The first wait with a 1.5 s hold inside it: (wall, game)."""
    replayclock.make(str(block))
    b = replayclock.Block(str(block))
    p = subprocess.Popen([str(waits)], env=env, stdout=subprocess.PIPE, text=True)
    time.sleep(0.5)                    # the program starts its first wait at 0.3 s
    b.hold()
    threading.Timer(1.5, lambda: b.request(1)).start()
    out, _ = p.communicate(timeout=60)
    return _table(out)["usleep"]


@linux
def test_a_hold_stops_the_games_clock(waits, tmp_path):
    wall, game = _held(waits, tmp_path / "blk", _env(tmp_path / "blk"))
    assert wall > 1500 and abs(game - 400) < 90


HIDDEN = r"""
#define _GNU_SOURCE
#include <dlfcn.h>
#include <stdio.h>
#include <time.h>
#include <unistd.h>
#include <sys/syscall.h>
/* what the envelope does: libc's own functions, looked up past the preload, in the program's call table */
struct { int (*now)(clockid_t, struct timespec *);
         int (*nap)(clockid_t, int, const struct timespec *, struct timespec *); } volatile slots = { (void *)1, (void *)1 };
char room[65536] = { 1 };
static long long real_ms(void) { struct timespec t; long r;
    __asm__ volatile("syscall" : "=a"(r) : "0"(228L), "D"(1L), "S"(&t) : "rcx", "r11", "memory");
    return t.tv_sec * 1000LL + t.tv_nsec / 1000000; }
int main(void)
{
    void *c = dlopen("libc.so.6", RTLD_LAZY);
    struct timespec t, a, b;
    long long w;
    int i;
    slots.now = dlsym(c, "clock_gettime"); slots.nap = dlsym(c, "clock_nanosleep");
    for (i = 0; i < 60; i++) usleep(50000);            /* the libraries go on waiting meanwhile */
    w = real_ms(); slots.now(1, &a); t = a;
    for (i = 0; i < 400; i++) {
        t.tv_nsec += 1000000; if (t.tv_nsec > 999999999) { t.tv_nsec -= 1000000000; t.tv_sec++; }
        slots.nap(1, TIMER_ABSTIME, &t, 0);
    }
    slots.now(1, &b);
    printf("%lld %lld\n", real_ms() - w, (b.tv_sec - a.tv_sec) * 1000LL + (b.tv_nsec - a.tv_nsec) / 1000000);
    return 0;
}
"""


@linux
def test_calls_the_copy_protection_hides_run_on_the_games_clock_too(tmp_path):
    """Guns N' Roses' millisecond loop reads the time and sleeps through slots its
    envelope filled straight from libc: at 2x and 4x it kept real time."""
    (tmp_path / "h.c").write_text(HIDDEN)
    exe = tmp_path / "waitsgame"
    subprocess.run(["gcc", "-w", "-no-pie", "-o", str(exe), str(tmp_path / "h.c"), "-ldl"], check=True)
    took = {}
    for on in ("0", "1"):
        replayclock.make(str(tmp_path / "blk"))
        replayclock.Block(str(tmp_path / "blk")).request(4)
        r = subprocess.run([str(exe)], env=_env(tmp_path / "blk", PAD_SPEED_GOT=on), timeout=60,
                           capture_output=True, text=True, check=True)
        took[on] = [int(x) for x in r.stdout.split()]
    assert abs(took["0"][0] - 400) < 60                 # missed by the preload alone
    assert abs(took["1"][0] - 100) < 60 and abs(took["1"][1] - 400) < 60


@linux
def test_no_clock_ever_steps_back(tmp_path):
    """A Godot game whose raw clock went back a microsecond in a hold never ran
    another physics tick, so a Barrels of Fun replay was deaf after its first pause."""
    src = tmp_path / "back.c"
    src.write_text("""#include <pthread.h>
#include <stdio.h>
#include <time.h>
static int back[12];
static volatile int over;
static void *run(void *a)
{
    int c = (int)(long)a;
    struct timespec t;
    long long was = 0, now;
    while (!over) {
        clock_gettime(c, &t);
        now = t.tv_sec * 1000000000LL + t.tv_nsec;
        if (now < was) back[c]++;
        was = now;
    }
    return 0;
}
int main(void)
{
    static const int clks[] = { 0, 1, 4, 5, 6, 7 };
    pthread_t th[6];
    int i;
    for (i = 0; i < 6; i++) pthread_create(&th[i], 0, run, (void *)(long)clks[i]);
    puts("on"); fflush(stdout);
    getchar();
    over = 1;
    for (i = 0; i < 6; i++) pthread_join(th[i], 0);
    for (i = 0; i < 6; i++) printf("%d:%d ", clks[i], back[clks[i]]);
    return 0;
}
""")
    exe = tmp_path / "waitsgame"
    subprocess.run(["gcc", "-O1", "-w", "-o", str(exe), str(src), "-lpthread"], check=True)
    replayclock.make(str(tmp_path / "blk"))
    b = replayclock.Block(str(tmp_path / "blk"))
    p = subprocess.Popen([str(exe)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
                         env=_env(tmp_path / "blk"))
    assert p.stdout.readline() == "on\n"
    for _ in range(12):
        for k in (1, 0, 4, 1, 2, 0):
            b.request(k) if k else b.hold()
            time.sleep(0.03)
    out = p.communicate("\n", timeout=30)[0]
    assert out.split() == ["0:0", "1:0", "4:0", "5:0", "6:0", "7:0"]


def test_the_jjp_rig_asks_for_the_hidden_calls():
    sh = (ROOT / "tools" / "jjp_emu" / "run_game.sh").read_text(encoding="utf-8")
    assert "PAD_SPEED_GOT=1" in sh and "PAD_SPEED_EXE=/game" in sh


class _Block:
    """A control block in memory, taken up at once."""
    def __init__(self):
        self.k, self.asks = 1.0, []

    def request(self, k):
        self.k = float(k)
        self.asks.append(self.k)

    def hold(self):
        self.request(0)

    def speed(self):
        return self.k

    def gap(self):
        return 0

    asked = speed


class _Rig:
    def __init__(self, block=True):
        self.real = 0.0
        self.block = _Block() if block else None
        self.frozen, self.said = [], []
        self.pace = replayclock.Pace(self.block, lambda: self.pace.now(), freeze=self.frozen.append,
                                  clock=lambda: self.real, say=self.said.append)

    def after(self, seconds):
        self.real += seconds
        self.pace.step()
        return round(self.pace.now())


def test_pace_follows_the_games_clock_through_speed_and_pause():
    r = _Rig()
    assert r.block.asks == [1.0]              # asked for at 1x too: a later pause can hold it
    assert r.after(2) == 2000
    r.pace.order("speed", 2.0)
    assert r.after(2) == 6000
    r.pace.order("pause")
    assert r.after(20) == 6000 and r.pace.info()["paused"]
    r.pace.order("speed", 4.0)                # waits for resume
    assert r.after(1) == 6000 and r.block.k == 0
    r.pace.order("resume")
    assert r.after(1) == 10000


def test_a_jump_runs_at_4x_to_the_moment_and_never_back():
    r = _Rig()
    r.pace.order("speed", 0.5)
    r.pace.order("jump", 8000)
    assert r.pace.info()["jump"] == 8000
    assert r.after(2) == 8000 and r.pace.info()["jump"] is None
    assert r.after(2) == 9000                 # back at the speed it had
    r.pace.order("jump", 1000)
    assert r.pace.info()["jump"] is None and "behind" in r.said[-1]


def test_a_game_that_cannot_keep_up_runs_slower_and_never_under_1x():
    r = _Rig()
    pass_ms = [100]                           # real ms one pass of the game's loop takes
    r.block.gap = lambda: int(pass_ms[0] * r.block.k)
    r.pace.order("speed", 4.0)
    r.after(1)
    assert r.block.k == 1.0 and "can't keep up with 4x" in r.said[-1]
    pass_ms[0] = 40
    for _ in range(10):
        r.after(.3)
    assert 1.9 < r.block.k <= 2.1             # 80 ms of the game's time between two passes
    r.pace.order("pause")
    r.after(1)
    r.pace.order("resume")
    assert r.pace.want == 4.0
    pass_ms[0] = 5
    for _ in range(10):
        r.after(.3)
    assert r.block.k == 4.0 and sum("keep up" in s for s in r.said) == 1


def test_stop_lets_a_held_game_go_on():
    r = _Rig()
    r.pace.order("pause")
    assert r.pace.order("stop") is True
    assert r.block.k == 1.0


def test_without_the_shim_only_pause_works():
    r = _Rig(block=False)
    assert not r.pace.info()["speeds"]
    r.pace.order("speed", 2.0)
    r.pace.order("jump", 9000)
    assert len(r.said) == 2 and r.after(1) == 1000
    r.pace.order("pause")
    assert r.after(5) == 1000
    r.pace.order("resume")
    assert r.frozen == [True, False] and r.after(1) == 2000
