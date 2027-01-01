"""PAD-2547: Rewind takes the running game back about ten seconds.

padrewind.c does it to the live game and is proven on the rig; what is pinned
here is what everything AROUND the game does when it goes back: the switch
block's fields, the helpers' memory, the ball feeder, the playfield window and
the tick on the Emulate tab.
"""
import os
import re
import shutil
import struct
import subprocess
import sys
import types

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RIG = os.path.join(ROOT, "tools", "spike2_emu")
pytestmark = pytest.mark.skipif(not os.path.isdir(RIG), reason="rig not present")
if RIG not in sys.path:
    sys.path.insert(0, RIG)


def _text(*name):
    with open(os.path.join(RIG, *name), encoding="utf-8") as f:
        return f.read()


class _Block(bytearray):
    def flush(self):
        pass

    def close(self):
        pass


def _put(b, **kw):
    import padsw
    for k, v in kw.items():
        struct.pack_into("<I", b, padsw.OFF_RW_ON + 4 * padsw.REWIND_FIELDS.index(k), v)


# --- the block ---------------------------------------------------------------

@pytest.mark.skipif(not shutil.which("gcc"), reason="no C compiler")
def test_the_c_header_puts_the_fields_where_python_reads_them(tmp_path):
    import padsw
    names = ["rw_" + n for n in padsw.REWIND_FIELDS] + ["rw_key", "rw_req"]
    src = tmp_path / "o.c"
    src.write_text('#include <stdio.h>\n#include <stddef.h>\n#include "padsw.h"\nint main(void){%s return 0;}\n'
                   % "".join('printf("%%zu ", offsetof(struct padsw_shm, %s));' % n for n in names))
    exe = tmp_path / "o"
    subprocess.run(["gcc", "-I", RIG, "-o", str(exe), str(src)], check=True)
    got = [int(x) for x in subprocess.check_output([str(exe)]).split()]
    assert got == [padsw.OFF_RW_ON + 4 * i for i in range(10)]


@pytest.mark.skipif(not sys.platform.startswith("linux") or not shutil.which("gcc")
                    or os.uname().machine != "x86_64", reason="x86-64 Linux with gcc")
def test_padrewind_builds_without_a_warning(tmp_path):
    r = subprocess.run(["gcc", "-O2", "-Wall", "-Werror", "-o", str(tmp_path / "p"),
                        os.path.join(RIG, "padrewind.c")], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr[:2000]


# --- helpers that remember ---------------------------------------------------

def test_a_helper_gets_back_what_it_kept_with_the_snapshot():
    import padsw
    b, mind, seen = _Block(4096), {"n": 0}, []
    w = padsw.RewindWatch(b, lambda: mind["n"],
                          lambda kept, sid: seen.append((kept, sid)))
    for sid in (1, 2, 3):
        mind["n"] = sid * 10
        _put(b, snap=sid)
        assert not w.step()
    _put(b, gen=1, to=2)
    assert w.step() is True
    assert seen == [(20, 2)]
    assert sorted(w.kept) == [1, 2]             # the future that never was is dropped
    assert not w.step()                         # and once only


def test_a_helper_started_after_the_snapshot_is_told_it_has_no_memory():
    import padsw
    b, seen = _Block(4096), []
    w = padsw.RewindWatch(b, lambda: 1, lambda kept, sid: seen.append(kept))
    _put(b, gen=1, to=7, snap=9)
    assert w.step() and seen == [None]


def _feeder(monkeypatch):
    import ballfeed
    f = ballfeed.Feeder.__new__(ballfeed.Feeder)
    for k in f.REMEMBERED + f.MOMENTS:
        setattr(f, k, None)
    f.seen, f.homebound, f.went_back = {}, [], set()
    f.my_gen = f.last_claim = 5
    f.human_at, f.pending, f.holding = None, ["x"], True
    return f


def test_the_feeder_goes_back_with_the_game(monkeypatch):
    f = _feeder(monkeypatch)
    f.van_game, f.feed_at, f.seen, f.homebound = 4, 101.0, {(8, 1): 3}, [99.0]
    kept = f.remember(100.0)
    f.van_game, f.feed_at, f.seen, f.homebound = 3, None, {(8, 1): 6}, []
    f.go_back(kept, 130.0)
    assert f.van_game == 4
    assert f.feed_at == 131.0                   # still one second away
    assert f.homebound == [129.0]
    assert f.seen == {(8, 1): 3}
    assert f.human_at == 130.0 and f.pending == []   # somebody is playing


@pytest.mark.parametrize("count,fires", [(3, False), (4, False), (5, True)])
def test_a_count_from_just_before_the_snapshot_feeds_no_ball(monkeypatch, count, fires):
    import ballfeed
    f = _feeder(monkeypatch)
    coil, now = (8, 1), {"c": count}
    monkeypatch.setattr(ballfeed.coilmap, "counter", lambda d, n, i: now["c"])
    f.go_back({**{k: None for k in f.REMEMBERED + f.MOMENTS}, "now": 0.0,
               "seen": {coil: 4}, "homebound": []}, 1.0)
    assert f.fired(None, coil) is fires
    assert f.fired(None, coil) is False
    now["c"] += 1
    assert f.fired(None, coil) is True          # and as ever from then on


# --- F8, the button and the window's words -----------------------------------

def test_the_rewind_line_steps_its_own_counter(monkeypatch):
    import padsw
    import swkeys
    b = _Block(4096)
    monkeypatch.setattr(padsw, "open_block", lambda *a, **k: b)
    monkeypatch.setattr(sys, "stdin", iter(["rewind\n", "rewind\n"]))
    assert swkeys.main() == 0
    assert struct.unpack_from("<I", b, padsw.OFF_RW_REQ)[0] == 2
    assert struct.unpack_from("<I", b, padsw.OFF_PAUSE_REQ)[0] == 0


class _Pipe:
    def __init__(self, *a, **k):
        self.calls = []

    def __getattr__(self, name):
        return lambda *a: self.calls.append((name,) + a) or True


def test_f8_and_the_button_ask_for_the_same_thing(monkeypatch):
    pf = pytest.importorskip("playfield")
    monkeypatch.setattr(pf, "SwitchPipe", _Pipe)
    keys = pf.KeyInput(types.SimpleNamespace(view=None, drv=None), [])
    keys.key("F8", True)
    keys.key("F8", False)
    assert keys.pipe.calls.count(("rewind",)) == 1
    run = types.SimpleNamespace(cuts=None, avail_ms=0)
    assert pf.Playfield.api_rewind(types.SimpleNamespace(keys=keys, run=run)) is True
    assert keys.pipe.calls.count(("rewind",)) == 2


def test_the_window_says_how_far_it_went():
    pf = pytest.importorskip("playfield")
    was = {"gen": 1, "none": 0, "back_ms": 0}
    assert pf.rewind_words(was, dict(was, gen=2, back_ms=9969)) == "Back 10 seconds"
    assert pf.rewind_words(was, dict(was, gen=2, back_ms=900)) == "Back 1 second"
    assert pf.rewind_words(was, dict(was, none=1)) == "Nothing to go back to yet"
    assert pf.rewind_words(was, was) is None
    assert pf.rewind_words(None, was) is None


@pytest.mark.parametrize("on,avail,want", [
    (0, 0, None), (1, 0, {"ready": False}), (1, 12000, {"ready": True})])
def test_the_button_shows_only_when_the_game_can_go_back(monkeypatch, tmp_path, on, avail, want):
    import padsw
    pf = pytest.importorskip("playfield")
    b = bytearray(4096)
    struct.pack_into("<I", b, 0, padsw.MAGIC)
    _put(b, on=on, avail_ms=avail)
    p = tmp_path / "padsw"
    p.write_bytes(bytes(b))
    monkeypatch.setattr(pf, "SW_PATH", str(p))
    run = pf.RunCtl(None, logdir=None)
    run.poll(10.0)
    assert run.dyn()["rewind"] == want


def test_f8_in_the_game_window_presses_nothing_in_the_game():
    src = _text("padglhost.c")
    at = src.index("PAD-2547: F8 takes the game back")
    assert "rw_key++" in src[at:at + 500] or "rw_key =" in src[at:at + 500]


# --- the run around it -------------------------------------------------------

def test_a_save_state_never_finds_the_copies():
    save, load = _text("savestate.sh"), _text("restorestate.sh")
    assert save.index("pad_rewind_stop") < save.index('"$CRIU" dump')
    assert "trap pad_rewind_again EXIT" in save
    assert load.index("pad_rewind_stop") < load.index("pad_rewind_again")
    assert "padrewind" in _text("killgame.sh")
    assert '"${PAD_REWIND:-1}" != 0' in _text("padpath.sh")


@pytest.mark.parametrize("ticked", [True, False])
def test_the_tick_reaches_the_run(ticked):
    with open(os.path.join(ROOT, "pinball_decryptor", "webui", "tabs", "emulate.py"), encoding="utf-8") as f:
        src = f.read()
    m = re.search(r"if not self\.emulate_rewind_var\.get\(\):\s+env\.append\(\"PAD_REWIND=0\"\)", src)
    assert m
    env = []
    exec(m.group(0), {"self": types.SimpleNamespace(
        emulate_rewind_var=types.SimpleNamespace(get=lambda: ticked)), "env": env})
    assert env == ([] if ticked else ["PAD_REWIND=0"])


def test_a_load_keeps_this_sessions_rewind_counts():
    """The saved switch block goes back whole, but not Rewind's words."""
    sys.path.insert(0, RIG)
    import padsw
    src = open(os.path.join(RIG, "restorestate.sh"), encoding="utf-8").read()
    n = padsw.SIZE - padsw.OFF_RW_ON
    keep = src.index("skip=%d count=%d" % (padsw.OFF_RW_ON, n))
    back = src.index("seek=%d conv=notrunc" % padsw.OFF_RW_ON)
    assert keep < src.index('of="$R$a" bs=4k conv=notrunc', keep) < back


def test_a_load_stops_rewind_before_it_kills_the_old_game():
    """With the snapshots still there the old terminal was reused as it died,
    and the load failed on it."""
    src = open(os.path.join(RIG, "restorestate.sh"), encoding="utf-8").read()
    assert src.index("pad_rewind_stop") < src.index("pad_pkill -9 -x game")
    again = src.rindex("pad_rewind_again")
    assert again > src.index("pad_pkill -9 -x game")
    # only the drawn room's follow-up (PAD-2616) comes after it
    after = [ln for ln in src[again:].splitlines()[1:] if ln.strip() and not ln.startswith("#")]
    assert len(after) == 1 and "rig_room.sh" in after[0]


_SLOW = r"""
#define main padrewind_main
#include "padrewind.c"
#undef main
#include <pthread.h>
static volatile int *beat;
static void *slow(void *n)
{   /* a thread in vfork() waits in the kernel and cannot be stopped until the child is done */
    int ms = (int)(long)n;
    if (!vfork()) { usleep(ms * 1000); _exit(0); }
    for (;;) { beat[ms > 1500 ? 2 : 1]++; usleep(1000); }
    return 0;
}
int main(void)
{
    int got, a, b, c;
    double t;
    beat = mmap(0, 4096, PROT_READ | PROT_WRITE, MAP_SHARED | MAP_ANONYMOUS, -1, 0);
    if (!(pid = fork())) {
        pthread_t th;
        pthread_create(&th, 0, slow, (void *)1400L);
        pthread_create(&th, 0, slow, (void *)1800L);
        for (;;) { beat[0]++; usleep(1000); }
    }
    usleep(200000);
    t = now();
    got = stop_all();
    t = now() - t;
    a = beat[0]; b = beat[1]; c = beat[2];
    usleep(500000);
    printf("%d %d %d %d %d\n", got, beat[0] > a, beat[1] > b, beat[2] > c, t < 3000);
    kill(pid, 9);
    return 0;
}
"""


@pytest.mark.skipif(not sys.platform.startswith("linux") or not shutil.which("gcc")
                    or os.uname().machine != "x86_64", reason="x86-64 Linux with gcc")
def test_no_thread_is_left_stopped_when_two_are_slow_to_stop(tmp_path):
    """PAD-2704: the second slow one was forgotten, stayed stopped, and the game's watchdog ended the game."""
    src, exe = tmp_path / "slow.c", tmp_path / "slow"
    src.write_text(_SLOW)
    subprocess.run(["gcc", "-O1", "-w", "-I", RIG, "-o", str(exe), str(src), "-lpthread"], check=True)
    r = subprocess.run([str(exe)], stdout=subprocess.PIPE, timeout=30)
    assert r.stdout.split() == [b"-1", b"1", b"1", b"1", b"1"]
