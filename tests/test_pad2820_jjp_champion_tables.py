"""PAD-2820: a Jersey Jack game restarted in attract, at the same second of every run: the runtime's copy of a champion
table's vtable held 16 functions, and Hobbit's Arkenstone tables have 18.  The crash left no record either."""
import os
import re
import shutil
import signal
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JJP = os.path.join(ROOT, "tools", "jjp_emu")
ENGINE = os.path.join(ROOT, "pinball_decryptor", "core", "video_mode", "engine")
on_linux = pytest.mark.skipif(not sys.platform.startswith("linux") or not shutil.which("gcc"), reason="needs gcc on Linux")


@pytest.fixture(scope="module")
def harness(tmp_path_factory):
    exe = str(tmp_path_factory.mktemp("hstd") / "harness")
    subprocess.run(["gcc", "-O1", "-w", "-std=gnu11", "-rdynamic", "-I" + ENGINE, "-o", exe,
                    os.path.join(ROOT, "tests", "jjp_hstd_harness.c"), os.path.join(ENGINE, "vm_engine.c"),
                    "-ldl", "-lpthread", "-lm"], check=True)
    return exe


def _run(harness, folder, what):
    return subprocess.run([harness, str(folder), what], capture_output=True, text=True, timeout=60)


@on_linux
def test_attract_shows_every_table_whatever_its_size(harness, tmp_path):
    r = _run(harness, tmp_path, "attract")
    assert r.returncode == 0, r.stdout[-3000:]
    for name in ("SMALL", "ARKENSTONE", "FASTEST"):
        assert "%s: store ours, enabled ours" % name in r.stdout and "PAGE " + name in r.stdout
    assert "UNKNOWN: store the game's, enabled the game's" in r.stdout and "PAGE UNKNOWN" in r.stdout


@on_linux
def test_a_jump_to_a_bad_address_is_recorded(harness, tmp_path):
    r = _run(harness, tmp_path, "bad")
    assert r.returncode == -signal.SIGSEGV
    record = (tmp_path / "pad_crash.log").read_text()
    assert record.count("[crash]") == 1 and "address 0xa1" in record
    assert "CRASH signal 11 at 0xa1" in r.stdout
    assert "h_attract_page" in r.stdout                    # who made the jump


def test_no_copy_of_a_vtable_has_a_size_of_its_own():
    for name in os.listdir(JJP):
        if name.endswith((".c", ".h")):
            with open(os.path.join(JJP, name), encoding="utf-8") as f:
                assert not re.search(r"memcpy\(\w+, vt - 2, \d+", f.read()), name
