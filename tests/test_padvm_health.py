"""PAD-1796: the Barrels of Fun runtime's health counts and crash records (tools/padvm/padvm_health.h).

The header reads the FAST lines the runtime already sees; a C harness feeds it lines as the board and the game send
them.  Needs gcc: Linux CI runs it; on Windows it skips (run it in WSL).  The rig proof (Dune, every driver and switch
count equal to the emulated board's own) is in docs/plans/machine_flight_recorder_spike3_pad1796.md."""
import os
import re
import shutil
import subprocess

import pytest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HARNESS = os.path.join(REPO, "tests", "padvm_health_harness.c")
needs_gcc = pytest.mark.skipif(os.name == "nt" or not shutil.which("gcc"), reason="needs gcc on Linux")


def _run(tmp_path):
    exe = str(tmp_path / "harness")
    r = subprocess.run(["gcc", "-O1", "-Wall", "-Wno-unused-function", "-o", exe, HARNESS, "-ldl", "-lpthread"],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    r = subprocess.run([exe, str(tmp_path)], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    return (tmp_path / "pad_health.log").read_text(), (tmp_path / "pad_crash.log").read_text()


@needs_gcc
def test_switch_edges_follow_the_board_lines(tmp_path):
    health, _ = _run(tmp_path)
    sw = {int(a): (int(b), int(c)) for a, b, c in re.findall(r"\[sw\] (\d+) on (\d+) off (\d+)", health)}
    assert 0x49 not in sw                      # active in SA: already, so its -L is no edge
    assert sw[0x4A] == (1, 0)                  # closed in SA: but reversed by SL: inactive until its -L
    assert 0 not in sw                         # the BICS board's -L:0 is not switch 0
    assert sw[0x38] == (3, 2)                  # split read put together; a repeated level is no edge
    assert sw[0x3B] == (1, 1)
    assert "switch edges 8," in health


@needs_gcc
def test_driver_pulses_holds_and_rule_fires(tmp_path):
    health, _ = _run(tmp_path)
    co = {a: tuple(map(int, (b, c, d))) for a, b, c, d in
          re.findall(r"\[coil\] (\w+) pulses (\d+) holds (\d+) rule fires (\d+)", health)}
    assert co["3"] == (2, 0, 0)                # TL:03,01 twice
    assert co["1E"] == (0, 2, 0)               # TL:1E,03 on, on again (no count), off, on
    assert co["10"] == (0, 0, 2)               # live rule (trigger 01): fires on 0x38 going active, until TL:10,02
    assert co["20"] == (0, 0, 1)               # pointed at 0x3B by a DL: split over writes, then armed by TL:20,00
    assert "coil fires 7," in health


@needs_gcc
def test_a_crash_record_says_who_sent_it(tmp_path):
    _, crash = _run(tmp_path)
    assert re.search(r"^\[start\] .* pid \d+, start 1$", crash, re.M)
    assert re.search(r"^\[crash\] .*: SIGSEGV, up \d+ s$", crash, re.M)
    assert "  sent by another program, pid 4242" in crash
    assert re.search(r"last switch edges:( \d+ [+-]\d+){8}$", crash, re.M)


def test_the_runtime_counts_before_any_video_mode_check():
    """The health counts run whether or not a video mode is installed: ph_in/ph_out come before the C.ok returns."""
    src = open(os.path.join(REPO, "tools", "padvm", "padvm_fast.c"), encoding="utf-8").read()
    assert '#include "padvm_health.h"' in src
    i = src.index("ph_in(fd, buf, r);")
    assert src.index("if (!C.ok) return r;") > i
    w = src.index("ph_out(fd, buf, n);")
    assert src.index("!C.ok || n == 0) return real_write", w) > w
    assert 'ph_init(getenv("PADVM_DIR"));' in src
