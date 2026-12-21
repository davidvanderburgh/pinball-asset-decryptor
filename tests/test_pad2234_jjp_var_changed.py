"""PAD-2234: the "When a variable changes" block on JJP and Pinball Brothers.

The C++ the blocks make takes a watched variable's starting value in quietly
(at the start, after a saved reload) and runs the script once each time it
changes after that.  The harness links the made file with stand-in jm_
functions and drives start, shot and always.
"""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

from pinball_decryptor.plugins.jjp import block_modes as J

ROOT = Path(__file__).resolve().parents[1]
SDK = ROOT / "tools" / "jjp_emu" / "modes" / "sdk"


def N(v):
    return {"k": "num", "v": v}


def fab(**hat):
    h = {"kind": "var_changed", "var": "fab", "test": "is", "value": 3, "when": "running"}
    h.update(hat)
    return {
        "vars": [{"name": "fab", "reset": "mode"}, {"name": "laps", "reset": "mode"}],
        "scripts": [
            {"hat": {"kind": "mode_start"},
             "do": [{"op": "set", "var": "fab", "value": N(0)}, {"op": "set", "var": "laps", "value": N(2)}]},
            {"hat": {"kind": "shot", "shot": "sw_a", "when": "running"},
             "do": [{"op": "change", "var": "fab", "by": N(1)}]},
            {"hat": {"kind": "shot", "shot": "sw_b", "when": "running"},
             "do": [{"op": "change", "var": "fab", "by": N(1)}]},
            {"hat": {"kind": "shot", "shot": "sw_c", "when": "running"},
             "do": [{"op": "change", "var": "fab", "by": N(1)}, {"op": "change", "var": "laps", "by": N(1)}]},
            {"hat": h, "do": [{"op": "score", "points": N(5000000)}, {"op": "set", "var": "fab", "value": N(0)}]},
            {"hat": {"kind": "var_changed", "var": "laps", "test": "any", "when": "running"},
             "do": [{"op": "score", "points": N(11)}]},
        ]}


GAME = {"switches": ["sw_a", "sw_b", "sw_c"], "lamps": [], "files": []}


def test_pad2234_jjp_checks_and_words():
    assert "var_changed" in J.HATS
    assert J.problems(fab(), GAME) == []
    assert any("no variable" in p for p in J.problems(fab(var=""), GAME))
    assert any("no variable called" in p for p in J.problems(fab(var="nope"), GAME))
    assert any("neither" in p for p in J.problems(fab(test="odd"), GAME))
    assert any("whole number" in p for p in J.problems(fab(value="x"), GAME))
    assert J.hat_words(fab()["scripts"][4]["hat"]) == "when fab becomes 3 while it runs"


def test_pad2234_jjp_cpp_takes_starting_values_in_quietly():
    c = J.to_cpp(fab(), "FAB", "fab")
    assert "static void jb_vsync()" in c
    start = c[c.index("static void start()"):c.index("static int shot")]
    assert start.rstrip().endswith("jb_vsync();   // PAD-2234: the values it starts with are not changes\n}") \
        or "jb_vsync();" in start.splitlines()[-2]
    assert ".always = always" in c
    assert "jb_vhit[0] && jb_vnow[0] == 3LL" in c


HARNESS = r'''
#include <cstdio>
#include <cstring>
#include "jjp_mode.h"
extern "C" {
extern const struct jm_mode *jm_mode_def;
static int running = 1;
int jm_running(void) { return running; }
void jm_score(long long p) { std::printf("score %lld\n", p); }
}
int main()
{
    const struct jm_mode *m = jm_mode_def;
    m->start();
    m->always(); m->always();             // the starting values: nothing
    const char *hits[] = {"sw_a", "sw_b", "sw_c", "sw_a", "sw_b", "sw_c"};
    for (const char *h : hits) { m->shot(h); m->always(); }
    m->always();
    return 0;
}
'''


def _gxx():
    return shutil.which("g++")


@pytest.mark.skipif(not _gxx() or sys.platform == "win32", reason="needs Linux g++")
def test_pad2234_jjp_fab_drops_on_a_host_harness():
    # fab becomes 3 on every third drop; laps changes on each sw_c
    want = ["score 5000000", "score 11", "score 5000000", "score 11"]
    with tempfile.TemporaryDirectory() as d:
        Path(d, "mode.cpp").write_text(J.to_cpp(fab(), "FAB", "fab"))
        Path(d, "main.cpp").write_text(HARNESS)
        exe = os.path.join(d, "fab")
        subprocess.run([_gxx(), "-std=c++20", "-Wall", "-Werror", "-I", str(SDK),
                        os.path.join(d, "mode.cpp"), os.path.join(d, "main.cpp"), "-o", exe],
                       check=True, capture_output=True, text=True)
        out = subprocess.run([exe], capture_output=True, text=True, check=True).stdout.split("\n")
    assert [l for l in out if l] == want
