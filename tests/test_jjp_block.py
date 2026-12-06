"""The JJP4 shared block (PAD-1925): layout, per-bit timing, unit rows, the
recording ring, and record / replay.

The C header (tools/jjp_emu/jjpshm.h) is the one definition; jjpblock.py is
its Python twin.  The gcc tests compile the header and check that the twin
matches it byte for byte: every offset, and the whole block after the same
publish sequence.
"""

import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EMU = os.path.join(ROOT, "tools", "jjp_emu")
sys.path.insert(0, EMU)

import jjpblock as jb  # noqa: E402
import jjprec  # noqa: E402

needs_gcc = pytest.mark.skipif(not sys.platform.startswith("linux") or not shutil.which("gcc"),
                               reason="compiles jjpshm.h with gcc (Linux)")

FIELDS = ["magic", "version", "game_pid", "in_frame", "out", "out_changes", "out_rise",
          "read_count", "write_count", "out_write_us", "out_rise_us", "out_fall_us",
          "out_pulse_us", "out_high_us", "out_ring_n", "out_ring", "unit_out", "unit_writes",
          "unit_write_us", "unit_in", "board_in", "rec_on", "rec_head", "rec_ring"]

HARNESS = r"""
#include <stdio.h>
#include <stdlib.h>
#include "jjpshm.h"
#define F(x) printf(#x " %zu\n", offsetof(struct jjp_shm, x));
int main(int argc, char **argv)
{
    if (argc < 2) {
        %FIELDS%
        printf("SIZE %zu\nREC %zu\n", sizeof(struct jjp_shm), sizeof(struct jjp_rec));
        return 0;
    }
    /* publish: lines "board unit now hex" on stdin, block to argv[1] */
    struct jjp_shm *s = calloc(1, sizeof *s);
    s->rec_on = 1;
    int board, unit; unsigned now; char hex[200];
    while (scanf("%d %d %u %199s", &board, &unit, &now, hex) == 4) {
        unsigned char buf[64]; size_t n = 0;
        for (; hex[2 * n] && n < 64; n++) sscanf(hex + 2 * n, "%2hhx", &buf[n]);
        jjp_out_publish(s, board, unit, buf, n, now);
    }
    FILE *f = fopen(argv[1], "wb");
    fwrite(s, sizeof *s, 1, f);
    fclose(f);
    return 0;
}
"""


@pytest.fixture(scope="module")
def harness(tmp_path_factory):
    d = tmp_path_factory.mktemp("jjpblock")
    src = d / "h.c"
    src.write_text(HARNESS.replace("%FIELDS%", " ".join("F(%s)" % f for f in FIELDS)))
    exe = d / "h"
    subprocess.run(["gcc", "-std=gnu11", "-O1", "-Wall", "-Werror", "-I", EMU,
                    str(src), "-o", str(exe)], check=True)
    return exe


@needs_gcc
def test_offsets_match_the_header(harness):
    out = subprocess.run([str(harness)], check=True, capture_output=True, text=True).stdout
    got = dict(line.split() for line in out.splitlines())
    for f in FIELDS:
        assert int(got[f]) == getattr(jb, "OFF_" + f.upper()), f
    assert int(got["SIZE"]) == jb.SHM_SIZE
    assert int(got["REC"]) == jb.REC.size


def _sequence():
    """A coil pulse, a PWM hold, LED traffic and two units' writes."""
    seq, t = [], 1000
    io = bytearray(64)
    for i in range(40):                       # byte 5 bit 2 held at 25 %
        io[5] = 0x04 if i % 4 == 0 else 0
        io[1] = 0x01 if 3 <= i < 35 else 0    # byte 1 bit 0: a 32 ms pulse
        seq.append((jb.BOARD_IO, 0, t, bytes(io)))
        t += 1000
    seq.append((jb.BOARDS["JJP_BOARD_LED"], 0, t, bytes(range(64))))
    seq.append((jb.BOARD_STEP, 3, t + 5, bytes([1, 2, 3, 4])))
    seq.append((jb.BOARD_LILY, 15, t + 9, b"\x80" * 64))
    seq.append((jb.BOARD_STEP, 3, t + 20, bytes([9, 9])))
    return seq


@needs_gcc
def test_python_publish_matches_c(harness, tmp_path):
    seq = _sequence()
    lines = "".join("%d %d %d %s\n" % (b, u, t, d.hex()) for b, u, t, d in seq)
    out = tmp_path / "block.bin"
    subprocess.run([str(harness), str(out)], input=lines, text=True, check=True)
    c = out.read_bytes()
    py = jb.Block(bytearray(jb.SHM_SIZE))
    py.put_u32(jb.OFF_REC_ON, 1)
    for b, u, t, d in seq:
        py.out_publish(b, u, d, t)
    assert len(c) == jb.SHM_SIZE
    if bytes(py.buf) != c:
        first = next(i for i in range(len(c)) if c[i] != py.buf[i])
        names = sorted((v, k) for k, v in vars(jb).items() if k.startswith("OFF_"))
        field = [k for v, k in names if v <= first][-1]
        pytest.fail("blocks differ first at %d (%s)" % (first, field))


def _block_after(seq):
    blk = jb.Block(bytearray(jb.SHM_SIZE))
    blk.init()
    for b, u, t, d in seq:
        blk.out_publish(b, u, d, t)
    return blk


def test_decode_pulse_hold_and_on():
    seq = _sequence()
    blk = _block_after(seq[:40])
    now = seq[39][2]
    # The 32 ms pulse on byte 1 bit 0 ended at write 35.
    st = blk.out_state(jb.BOARD_IO, 1, 0x01, now)
    assert st["state"] == "pulse" and st["ms"] == 32.0
    # The 1-in-4 pattern on byte 5 bit 2: a hold at 25 %.
    st = blk.out_state(jb.BOARD_IO, 5, 0x04, now)
    assert st["state"] == "hold" and st["duty"] == 0.25
    assert blk.out_state(jb.BOARD_IO, 7, 0x80, now)["state"] == "off"
    # A bit held solid: on, with how long.
    io = bytearray(64)
    io[2] = 0x10
    for i in range(10):
        blk.out_publish(jb.BOARD_IO, 0, bytes(io), now + 1000 * (i + 1))
    st = blk.out_state(jb.BOARD_IO, 2, 0x10, now + 10_000)
    assert st["state"] == "on" and st["ms"] == 9.0
    # The pulse report fades, and a board gone quiet is no longer a hold.
    later = now + jb.PULSE_SHOW_US + 50_000
    assert blk.out_state(jb.BOARD_IO, 1, 0x01, later)["state"] == "off"
    assert blk.out_state(jb.BOARD_IO, 5, 0x04, later)["state"] == "off"


def test_timing_survives_clock_wrap():
    blk = jb.Block(bytearray(jb.SHM_SIZE))
    f = bytearray(64)
    f[0] = 1
    blk.out_publish(jb.BOARD_IO, 0, bytes(f), 0xFFFFF000)
    blk.out_publish(jb.BOARD_IO, 0, bytes(64), 0x00000E00)   # 0x1E00 us later
    assert blk.out_timing(jb.BOARD_IO, 0)[2] == 0x1E00


def test_unit_rows_and_names():
    assert jb.unit_of("100") == 0 and jb.unit_of("115") == 15 and jb.unit_of("3") == 3
    blk = _block_after(_sequence())
    assert blk.unit_frame(jb.UNIT_STEP, 3)[:4] == bytes([9, 9, 3, 4])
    assert blk.unit_writes(jb.UNIT_STEP, 3) == 2
    assert blk.unit_frame(jb.UNIT_LILY, 15) == b"\x80" * 64
    assert blk.unit_writes(jb.UNIT_LILY, 0) == 0
    # IN routes: units and boards each read their own row; IO and CAB share.
    blk.set_unit_in(jb.UNIT_STEP, 3, b"\x05")
    blk.set_board_in(jb.BOARDS["JJP_BOARD_ACC"], b"\x07")
    assert blk.in_serve(jb.BOARD_STEP, 3)[0] == 5 and blk.in_serve(jb.BOARD_STEP, 2)[0] == 0
    assert blk.in_serve(jb.BOARDS["JJP_BOARD_ACC"], 0)[0] == 7
    assert blk.in_serve(jb.BOARD_CAB, 0) == blk.in_frame()


def test_ring_is_silent_unless_recording():
    blk = _block_after(_sequence())
    assert blk.u32(jb.OFF_REC_HEAD) == 0


def test_record_then_replay_round_trip(tmp_path):
    seq = _sequence()
    live = jb.Block(bytearray(jb.SHM_SIZE))
    live.init()
    live.set_unit_in(jb.UNIT_STEP, 3, b"\x01\x02")       # the starting IN state
    path = str(tmp_path / "s.jjprec")
    done = threading.Event()
    stats = {}

    def rec():
        stats.update(jjprec.record(live, path, devices={"coils": ["c1"]},
                                   poll=0.001, stop=done.is_set))
    th = threading.Thread(target=rec)
    th.start()
    for _ in range(500):
        if live.u32(jb.OFF_REC_ON):
            break
        time.sleep(0.002)
    for b, u, t, d in seq:
        live.out_publish(b, u, d, jb.now_us())
    live.rec_push(jb.REC_IN, jb.BOARD_IO, 0, live.in_frame(), jb.now_us())
    done.set()
    th.join(5)
    assert stats == {"frames": len(seq) + 1, "out": len(seq), "in": 1, "lost": 0}
    assert live.u32(jb.OFF_REC_ON) == 0

    hdr, recs, trailer = jjprec.read_file(path)
    assert hdr["devices"] == {"coils": ["c1"]} and trailer["frames"] == len(seq) + 1
    assert [r[4] for r in recs if r[1] == jb.REC_OUT] == [d for _, _, _, d in seq]
    assert all(b >= a for a, b in zip([r[0] for r in recs], [r[0] for r in recs][1:]))

    replayed = jb.Block(bytearray(jb.SHM_SIZE))
    assert jjprec.replay(replayed, path, speed=0) == len(seq) + 1
    for b in range(jb.BOARD_COUNT):
        assert replayed.out_frame(b) == live.out_frame(b)
    for name in ("OFF_OUT_CHANGES", "OFF_OUT_RISE", "OFF_UNIT_OUT", "OFF_UNIT_WRITES",
                 "OFF_UNIT_IN", "OFF_OUT_RING"):
        lo = getattr(jb, name)
        hi = min(v for k, v in vars(jb).items() if k.startswith("OFF_") and v > lo)
        assert bytes(replayed.buf[lo:hi]) == bytes(live.buf[lo:hi]), name
    assert replayed.in_frame() == live.in_frame()


def test_replay_refuses_a_live_block(tmp_path):
    path = str(tmp_path / "e.jjprec")
    blk = jb.Block(bytearray(jb.SHM_SIZE))
    blk.init()
    jjprec.record(blk, path, stop=lambda: True, poll=0)
    blk.out_publish(jb.BOARD_IO, 0, bytes(64), jb.now_us())   # a board written just now
    with pytest.raises(RuntimeError):
        jjprec.replay(blk, path, speed=0)
    assert jjprec.replay(blk, path, speed=0, force=True) == 0


def test_dump_is_json_lines(tmp_path, capsys):
    path = str(tmp_path / "d.jjprec")
    blk = jb.Block(bytearray(jb.SHM_SIZE))
    blk.init()
    done = []
    th = threading.Thread(target=lambda: jjprec.record(blk, path, poll=0.001,
                                                       stop=lambda: bool(done)))
    th.start()
    while not blk.u32(jb.OFF_REC_ON):
        time.sleep(0.001)
    blk.out_publish(jb.BOARD_STEP, 2, b"\xaa", jb.now_us())
    done.append(1)
    th.join(5)
    jjprec.dump(path)
    line = capsys.readouterr().out.strip()
    assert '"board": "step"' in line and '"unit": 2' in line and '"data": "aa"' in line


def test_state_lines_name_what_is_moving():
    seq = _sequence()
    blk = _block_after(seq)
    lines = jb.state_lines(blk, seq[-1][2])
    assert any(l.startswith("io    byte  5 bit 2  hold") for l in lines)
    assert any(l.startswith("step3  2 writes") for l in lines)


def _stepper_run(order, t0=1000000, frames=200):
    """IO frames every 1 ms, the stepper (byte 5 bits 0-3) one phase per 2 ms."""
    blk = jb.Block(bytearray(jb.SHM_SIZE))
    blk.init()
    f = bytearray(64)
    for j in range(frames):
        f[5] = jb.STEPPER_PHASES[order[(j // 2) % 8]]
        blk.out_publish(jb.BOARD_IO, 0, f, t0 + j * 1000)
    return blk, t0 + frames * 1000


def test_io_stepper_direction_rate_and_stop():
    fwd, now = _stepper_run(list(range(8)))
    s = jb.stepper_state(fwd, jb.BOARD_IO, 5, 0, now)
    assert s['moving'] and s['direction'] == '+'
    assert abs(s['steps_per_s'] - 500) < 30
    rev, now = _stepper_run(list(range(7, -1, -1)))
    s = jb.stepper_state(rev, jb.BOARD_IO, 5, 0, now)
    assert s['moving'] and s['direction'] == '-'
    # stopped: the last phase stays energised, nothing rises any more
    f = bytearray(fwd.out_frame(jb.BOARD_IO))
    for j in range(40):
        fwd.out_publish(jb.BOARD_IO, 0, f, now + j * 1000)
    s = jb.stepper_state(fwd, jb.BOARD_IO, 5, 0, now + 400000)
    assert not s['moving'] and s['energised'] and s['phase'] is not None
    assert any('stepper stopped, held at phase' in ln
               for ln in jb.state_lines(fwd, now + 400000))
