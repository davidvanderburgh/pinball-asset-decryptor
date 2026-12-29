"""PAD-2467: player names in the score feed the Jersey Jack, Pinball Brothers and Chicago Gaming runtimes share
(tools/jjp_emu/pad_names.h in jjp_feed.c), run through its harness against a stand-in for the app."""

import os
import re
import shutil
import subprocess
import sys

import pytest

from tests.test_pad2467_names_proc import _App

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NAMES_H = os.path.join(ROOT, "tools", "jjp_emu", "pad_names.h")
RUNTIME = os.path.join(ROOT, "tools", "spike2_emu", "modes", "sdk", "pad_mode_runtime.c")

needs_gcc = pytest.mark.skipif(not sys.platform.startswith("linux") or not shutil.which("gcc"),
                               reason="the harness builds with gcc on Linux")


def _func(text, name):
    m = re.search(r"^static [^\n;=]*\b%s\([^;{]*\)\n\{.*?^\}" % name, text, re.S | re.M)
    assert m, name
    return m.group(0)


def test_the_reader_is_the_spike_runtimes_own():
    ours, theirs = (open(p, encoding="utf-8").read().replace("\r\n", "\n") for p in (NAMES_H, RUNTIME))
    for name in ("nm_ws", "nm_str", "nm_skip", "nm_list", "nm_read", "nm_body", "nm_whole", "nm_wave"):
        theirs_now = _func(theirs, name)
        if name == "nm_read":       # PAD-2655: only the Spike games give a player the handicap that comes with the name
            for more in ("""        else if (str_eq(key, "levels")) p = nm_levels(p, end, o->level);\n""", ", o->level[i] = 0"):
                assert theirs_now.count(more) == 1
                theirs_now = theirs_now.replace(more, "")
        assert _func(ours, name) == theirs_now, name


def test_every_build_knows_the_header():
    from pinball_decryptor.plugins.jjp import custom_modes
    for rel in ("tools/cgc_emu/build_feed.py", "tools/padvm/build.py"):
        assert "pad_names.h" in open(os.path.join(ROOT, rel), encoding="utf-8").read(), rel
    assert "pad_names.h" in [os.path.basename(p) for p in custom_modes.runtime_sources()]


@pytest.fixture(scope="module")
def harness(tmp_path_factory):
    out = str(tmp_path_factory.mktemp("h") / "jjp_feed_harness")
    subprocess.run(["gcc", "-O1", "-Wall", "-Wextra", "-Wno-unused-function", "-o", out,
                    os.path.join(ROOT, "tests", "jjp_feed_harness.c"), "-lpthread"], check=True)
    return out


def _run(harness, d, port, script):
    (d / "scorefeed.cfg").write_text("feed http://127.0.0.1:%d/scores\nlive\n" % port)
    (d / "s.txt").write_text(script)
    p = subprocess.run([harness, str(d), str(d / "s.txt")], capture_output=True, encoding="utf-8", timeout=60)
    assert p.returncode == 0, p.stderr
    return [x for x in p.stdout.splitlines() if x != "BANNER off"], p.stderr


def _turn(p, extra=""):
    return "ball %d\nscore %d %d00\nscorehook\nsleep 500\n%sballend\nsleep 60\n" % (p, p, p, extra)


GAME = "names 1\nstart\n" + _turn(1, "players 4\n") + "".join(_turn(p) for p in (1, 2, 3, 4, 1)) + "attract\n"


@needs_gcc
def test_each_turn_shows_and_speaks_the_right_name(harness, tmp_path):
    app = _App(["Ann", "Bob", "Zoë", ""])
    out, log = _run(harness, tmp_path, app.srv.server_port, GAME)
    assert [x for x in out if x[0] == "H"] == ["HERE 1 9 2205", "HERE 3 9 2205"], log
    # an extra ball is the same turn; Bob has no voice, player 4 no name
    assert [x for x in out if x[0] != "H"] == ["BANNER 1 Ann", "VOICE 1 9", "BANNER 2 Bob", "BANNER 3 Zoe", "VOICE 3 9",
                                               "BANNER 1 Ann", "VOICE 1 9"], log
    assert app.gets[:3] == ["/names/voice/9/1", "/names/voice/9/2", "/names/voice/9/3"]
    report = [b for _h, b in app.posts if "event" not in b]
    assert len(report) == 1 and report[0]["names"] == ["Ann", "Bob", "Zoë", ""]
    assert [h for h, b in app.posts if "event" not in b] == [None]
    assert {h for h, b in app.posts if "event" in b} == {"1"}
    assert "names" not in app.posts[0][1] and app.posts[-2][1]["names"] == ["Ann", "Bob", "Zoë", ""]


@needs_gcc
def test_a_voice_waits_for_the_score_being_read(harness, tmp_path):
    app = _App(["Ann"])
    out, log = _run(harness, tmp_path, app.srv.server_port,
                    "names 1\nbusy 1\nstart\nball 1\nsleep 700\nscore 1 5\nbusy 0\nsleep 300\nballend\nattract\n")
    assert [x for x in out if x[0] != "H"] == ["BANNER 1 Ann", "VOICE 1 9"], log


@needs_gcc
def test_no_names_no_app_or_a_host_that_never_asks(harness, tmp_path):
    app = _App([])
    out, _log = _run(harness, tmp_path, app.srv.server_port, GAME)
    assert out == [] and app.gets == [] and all("names" not in b for _h, b in app.posts)
    app.names = ["Ann"]
    app.posts.clear()
    out, _log = _run(harness, tmp_path, app.srv.server_port, GAME.replace("names 1\n", ""))
    assert out == [] and {h for h, _b in app.posts} == {None} and all("names" not in b for _h, b in app.posts)
    app.srv.shutdown()
    app.srv.server_close()
    out, _log = _run(harness, tmp_path, app.srv.server_port, "names 1\nstart\n" + _turn(1) + _turn(2) + "attract\n")
    assert out == []


@needs_gcc
def test_player_1_waits_for_a_slow_app(harness, tmp_path):
    app = _App(["Ann"])
    app.wait = 0.8
    out, log = _run(harness, tmp_path, app.srv.server_port,
                    "names plain\nstart\nball 1\nsleep 2500\nscore 1 5\nballend\nattract\n")
    assert [x for x in out if x[0] != "H"] == ["BANNER 1 Ann", "VOICE 1 9"], log
    assert app.posts[0][0] == "plain"
