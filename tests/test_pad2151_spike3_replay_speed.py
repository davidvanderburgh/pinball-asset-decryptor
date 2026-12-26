"""PAD-2151: a Spike 3 game's replay has speeds, a jump and a true pause.

s3speed.so (tools/replay/padspeed.c) runs the game's clocks K times the wall's, from a 16-byte control block in the
slot; s3speed.py reads and writes that block; s3replay.py's feeder reckons the game's time by the same speed and
writes the frozen time of a pause into the block. The rig proof is in docs/plans/spike3_replay_speed_pad2151.md.
"""
import importlib.util
import os
import struct
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
S3 = os.path.join(ROOT, "tools", "spike3_emu")


def _load(name):
    sys.path.insert(0, S3)
    try:
        spec = importlib.util.spec_from_file_location(name + "_pad2151", os.path.join(S3, name + ".py"))
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        return m
    finally:
        sys.path.remove(S3)


def _block(tmp_path, req=0, now=1000, paused=0):
    p = tmp_path / "speed"
    p.write_bytes(struct.pack("<4I", 0x50533353, req, now, paused))
    return str(p)


def test_the_block_is_read_and_written_as_the_preload_reads_it(tmp_path):
    sp = _load("s3speed")
    b = sp.Block(_block(tmp_path))
    assert b.ok() and b.speed() == 1.0 and b.paused_ms() == 0
    assert b.request(2) == 2.0 and b.asked() == 2.0
    assert b.request(1000) == 64.0 and b.request(0) == 0.1            # held to what the preload takes
    b.add_paused(1500)
    b.add_paused(-5)                                                  # never takes time back
    b.add_paused(250)
    raw = open(b.p, "rb").read()
    assert struct.unpack("<4I", raw) == (0x50533353, 100, 1000, 1750)
    b.hold()                                                          # a pause: the clock stands, 1 = HOLD
    assert b.asked() == 0.0 and struct.unpack_from("<I", open(b.p, "rb").read(), 4)[0] == 1
    held = sp.Block(_block(tmp_path, req=1, now=1))                   # the preload answers HOLD with 1
    assert held.speed() == 0.0


def test_no_block_is_one_speed(tmp_path):
    sp = _load("s3speed")
    b = sp.Block(str(tmp_path / "none"))
    assert not b.ok() and b.speed() == 1.0 and b.paused_ms() == 0
    (tmp_path / "bad").write_bytes(b"\0" * 16)
    assert not sp.Block(str(tmp_path / "bad")).ok()


def test_the_feeders_clock_runs_at_the_speed_in_effect_and_stands_while_held():
    s3 = _load("s3replay")
    t = [100.0]
    k = [1.0]
    c = s3.GameClock(lambda: k[0], clock=lambda: t[0])
    t[0] += 2.0
    assert c.now() == 2000.0
    k[0] = 2.0
    t[0] += 1.5
    assert c.now() == 5000.0                                          # 1.5 s at 2x
    c.hold(True)
    t[0] += 30.0
    assert c.now() == 5000.0                                          # paused: the game's time stands
    c.hold(False)
    k[0] = 0.25
    t[0] += 4.0
    assert c.now() == 6000.0


def test_the_feeder_speaks_the_control_files_commands():
    s3 = _load("s3replay")
    assert s3.JUMP_SPEED == 4.0 and s3.SPEEDS == (0.25, 8.0)
    src = open(os.path.join(S3, "s3replay.py"), encoding="utf-8").read()
    for what in ('what == "speed"', 'what == "jump"', "blk.hold()", "blk.request(resume_k)",
                 "blk.request(JUMP_SPEED)"):
        assert what in src
    # a pause with the speed block never stops the game: a SIGSTOP runs its watchdog timer on, and it ends itself
    freeze = src[src.index("def freeze():"):src.index("def thaw():")]
    assert freeze.index("blk.hold()") < freeze.index("game_pids(slot)")


def test_the_rig_builds_and_preloads_the_speed_shim():
    build = open(os.path.join(S3, "s3build.sh"), encoding="utf-8").read()
    run = open(os.path.join(S3, "s3run.sh"), encoding="utf-8").read()
    launch = open(os.path.join(S3, "s3launch.sh"), encoding="utf-8").read()
    assert "s3speed.so" in build and "replay/padspeed.c" in build and "s3speed.so" in launch
    assert "PAD_S3_SPEED=/run/padspeed" in run and "padspeed=$SD/speed" in run
    c = open(os.path.join(S3, "..", "replay", "padspeed.c"), encoding="utf-8").read()
    assert "if (!w_on && (raw || pause_total_ms())) {\n        w_on = 1;" in c      # on from the first request, 1x too
    assert "speed0 or 1.0" in open(os.path.join(S3, "s3replay.py"), encoding="utf-8").read()
    assert "#define S3SP_HOLD 1u" in c and "if (k == S3SP_HOLD) return 0;" in c
    for fn in ("clock_gettime", "nanosleep", "pthread_cond_timedwait", "timer_settime", "ppoll", "syscall"):
        assert '__asm__("%s")' % fn in c or "%s(" % fn in c
