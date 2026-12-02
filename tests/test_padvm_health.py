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


def _run(tmp_path, *mode):
    exe = str(tmp_path / "harness")
    r = subprocess.run(["gcc", "-O1", "-Wall", "-Wno-unused-function", "-o", exe, HARNESS, "-ldl", "-lpthread"],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    r = subprocess.run([exe, str(tmp_path), *mode], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    return (tmp_path / "pad_health.log").read_text(), (tmp_path / "pad_crash.log").read_text()


def _counts(health):
    sw = {int(a): (int(b), int(c)) for a, b, c in re.findall(r"\[sw\] (\d+) on (\d+) off (\d+)", health)}
    co = {a: tuple(map(int, (b, c, d))) for a, b, c, d in
          re.findall(r"\[coil\] (\w+) pulses (\d+) holds (\d+) rule fires (\d+)", health)}
    return sw, co


@needs_gcc
def test_pinball_brothers_frames(tmp_path):
    """Pinball Brothers' own I/O board (Alien, ABBA, Queen): binary frames, told from FAST by the game's first write."""
    health, _ = _run(tmp_path, "pb")
    sw, co = _counts(health)
    assert 5 not in sw                         # came before the game's first write: the board kind not known yet
    assert 42 not in sw                        # made in the read-switch reply already, so its change frame is no edge
    assert sw[43] == (1, 0)
    assert sw[37] == (2, 1)                    # a frame split over two reads put together
    assert sw[39] == (1, 1)
    assert "switch edges 6," in health
    assert co["1"] == (1, 0, 0)                # mode 5 a pulse; mode 0 only configures
    assert co["2"] == (0, 2, 0)                # mode 7 and 0x4A both held on; 0x4B fires nothing
    assert co["3"] == (1, 0, 0)                # the long form, split over two writes
    assert co["10"] == (0, 0, 2)               # switch 37's rule, made twice
    assert co["11"] == (0, 0, 1) and co["12"] == (0, 0, 1)
    assert "coil fires 8," in health


@needs_gcc
def test_spooky_warden_messages(tmp_path):
    """Spooky's Warden (Scooby-Doo, Beetlejuice, Texas Chainsaw, Evil Dead), read through the Unity runtime."""
    health, _ = _run(tmp_path, "warden")
    sw, co = _counts(health)
    assert 5 not in sw and 16 not in sw         # before the board was known; made in the get_switch_state reply
    assert sw[17] == (1, 0)
    assert sw[14] == (2, 1)                    # a stepper reply's byte that looks like a message start is no switch
    assert sw[42] == (1, 0)
    assert "switch edges 5," in health
    assert co["3"] == (1, 0, 0)
    assert co["4"] == (0, 2, 0)                # 131 on a coil held already fires nothing; after 130 it does
    assert co["5"] == (0, 2, 0)                # 191's hold timed out, so 131 holds it again
    assert co["14"] == (0, 0, 1)               # switch 14's rule, until 147 cleared it
    assert co["15"] == (0, 0, 1)               # the flipper button's coil
    assert "coil fires 7," in health


@needs_gcc
def test_spooky_pinotaur_messages(tmp_path):
    """Spooky's Pinotaur (Halloween, Ultraman): every message says its own length."""
    health, _ = _run(tmp_path, "pinotaur")
    sw, co = _counts(health)
    assert 16 not in sw
    assert sw[14] == (2, 1)
    assert sw[42] == (1, 0)                    # after a row read back full of bytes like a message start
    assert "switch edges 4," in health
    assert co["3"] == (1, 0, 0)
    assert co["4"] == (0, 2, 0)                # patter on a coil held already fires nothing; after 22 it does
    assert co["14"] == (0, 0, 1) and co["15"] == (0, 0, 1)
    assert "coil fires 5," in health


@needs_gcc
def test_a_fault_mono_handles_is_no_crash(tmp_path):
    """Mono turns a fault in managed code into an exception and returns: that record comes back out."""
    exe = str(tmp_path / "harness")
    r = subprocess.run(["gcc", "-O1", "-Wall", "-Wno-unused-function", "-o", exe, HARNESS, "-ldl", "-lpthread"],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    r = subprocess.run([exe, str(tmp_path), "mono"], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    crash = (tmp_path / "pad_crash.log").read_text()
    assert len(re.findall(r"^\[crash\]", crash, re.M)) == 1
    assert "SIGFPE" not in crash
    assert "  sent by another program, pid 4242" in crash
    assert "afterwards: the game's own handler returned" in crash


def test_the_spooky_unity_runtime_counts_the_board():
    """padgate.c counts what really goes to the board (after the video-mode gate) and what comes back."""
    src = open(os.path.join(REPO, "tools", "spooky_emu", "modes", "unity", "padgate.c"), encoding="utf-8").read()
    assert "pad_count_out(fd, tmp, w);" in src                 # the gate's filtered bytes
    assert "pad_count_out(gate_fd, m, w);" in src              # the kick
    assert src.count("pad_count_in(fd, buf") == 2              # read and read_serial
    unity = open(os.path.join(REPO, "tools", "spooky_emu", "modes", "unity", "padunity.c"), encoding="utf-8").read()
    assert '#include "../../../padvm/padvm_health.h"' in unity
    assert "ph_handled_ok = 1; ph_init(dir);" in unity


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


def test_the_pinball_brothers_runtime_counts_before_any_video_mode_check():
    src = open(os.path.join(REPO, "tools", "padvm", "padvm_pbio.c"), encoding="utf-8").read()
    assert '#include "padvm_health.h"' in src
    assert len(re.findall(r"ph_any_in\(fd, buf, r\);[^\n]*\n\s*if \(!C\.ok\) return r;", src)) == 2   # read, __read_chk
    assert "ph_any_in(fd, s, (long)strlen(s));\n        if (!C.ok || !C.fast) return r;" in src   # Predator's fgets
    w = src.index("ph_any_out(fd, buf, n);")
    assert src.index("!C.ok || fd < 0", w) > w
    assert 'if (role == 1) ph_init(getenv("PADVM_DIR"));' in src
