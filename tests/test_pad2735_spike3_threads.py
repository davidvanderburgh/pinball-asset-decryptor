"""PAD-2735: a Spike 2 or Spike 3 game starts a thread for every tick of its 60 Hz timer, and a Spike 3 game on some screens
for every picture, and qemu loses 27 to 39 KB with each one that ends (AC/DC grew 2.3 MB a second, Godzilla 1.6).
tools/spike2_emu/padtimer.c (padtimer.so there, a part of s3thr.so on Spike 3) and spike3_emu/s3thr.c use finished threads again.
"""
import os
import re
import shutil
import subprocess
import sys

import pytest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RIG = os.path.join(REPO, "tools", "spike3_emu")
S2 = os.path.join(REPO, "tools", "spike2_emu")


def _read(*parts):
    with open(os.path.join(RIG, *parts), encoding="utf-8") as f:
        return f.read()


@pytest.mark.skipif(not sys.platform.startswith("linux") or not shutil.which("gcc"), reason="builds and runs a Linux program")
@pytest.mark.parametrize("name,count", [("spike3_timer.c", r"threads (\d+)"), ("spike3_threads.c", r"real (\d+)")])
def test_the_work_is_done_as_before_on_far_fewer_threads(tmp_path, name, count):
    """The programs check the rest themselves. Timer: a tick beside a slow one, the signals held, a deleted timer, a plain
    signal timer left alone.  Threads: ids, results, join, detach, a stack of its own.  Both: a fork, pthread_exit."""
    shim, prog = str(tmp_path / "s3thr.so"), str(tmp_path / "prog")
    subprocess.run(["gcc", "-O2", "-Wall", "-Werror", "-shared", "-fPIC", "-o", shim, os.path.join(RIG, "s3thr.c"),
                    os.path.join(S2, "padtimer.c"), "-ldl", "-lpthread"], check=True)
    subprocess.run(["gcc", "-O1", "-o", prog, os.path.join(REPO, "tests", name), "-lpthread"], check=True)
    threads = {}
    for way, env in (("library", {}), ("shim", {"LD_PRELOAD": shim})):
        run = subprocess.run([prog], capture_output=True, text=True, timeout=90, env={**os.environ, **env})
        assert run.returncode == 0 and run.stdout.endswith("ok\n"), (way, run.stdout, run.stderr)
        threads[way] = int(re.search(count, run.stdout).group(1))
    assert threads["library"] >= 200 and threads["shim"] <= 120, threads


def test_every_run_under_qemu_gets_it_and_a_mac_does_not():
    run = _read("s3run.sh")
    gate = re.search(r"if \[ -e \"\$B/s3thr\.so\" \].*?\nfi\n", run, re.S).group(0)
    assert '"$NATIVE" != 1' in gate and "/usr/lib/pad/s3thr.so" in gate
    assert "s3thr.so" in _read("s3build.sh") and "$S2/padtimer.c" in _read("build_prebuilt.sh")
    assert "s3thr.so" in _read("prebuilt", "SOURCES.sha256") and os.path.isfile(os.path.join(RIG, "prebuilt", "s3thr.so"))


def test_every_spike2_run_gets_the_timer_too():
    run = _read("..", "spike2_emu", "run_game.sh")
    assert run.count("LD_PRELOAD=${PAD_REC_SO:+$PAD_REC_SO:}${PAD_TIMER_SO:+$PAD_TIMER_SO:}") == 2, "both ways in: pivot and chroot"
    assert '[ -e "$R/lib/padtimer.so" ] && [ "${PAD_TIMER_THREADS:-1}" != 0 ] && PAD_TIMER_SO=/lib/padtimer.so' in run
    build = _read("..", "spike2_emu", "build.sh")
    assert '-o "$R/lib/padtimer.so"' in build and 'pad_prebuilt_put "$RIG/prebuilt" padtimer.so' in build
    assert "padtimer.c) ;;" in build, "it must not be linked into hwshim.so, which has a timer_create of its own"
    assert "padtimer.so" in _read("..", "spike2_emu", "prebuilt", "SOURCES.sha256")
    assert os.path.isfile(os.path.join(S2, "prebuilt", "padtimer.so"))
