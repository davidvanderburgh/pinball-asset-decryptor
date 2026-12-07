"""PAD-1956: the JJP Emulate tab's Status card and Security key card.

David, with Godfather running: "why does it show "stopped" in the corner when
it's clearly running?"  The game runs as root and only root may read its
/proc root link; the app polls as the desktop user, so it counted no game.
And: "we should also be showing the security key status more clearly - like
our purple dongle icon with a green check mark next to it."
"""
import os
import shutil
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PADPATH = os.path.join(ROOT, "tools", "jjp_emu", "padpath.sh")

from pinball_decryptor.webui import emulate_jjp_core as jjp      # noqa: E402


def test_a_key_the_rig_sees_is_a_green_check():
    tone, text = jjp.key_badge({"dongle_present": "1"})
    assert tone == "ok" and text.startswith("Key found")


def test_a_key_in_the_pc_not_yet_handed_over_is_amber():
    assert jjp.key_badge({"dongle_present": "0", "key_on_pc": "1"})[0] == "wait"


def test_no_key_is_a_red_cross_that_says_plug_it_in():
    tone, text = jjp.key_badge({"dongle_present": "0"})
    assert tone == "bad" and "purple JJP key" in text


def test_a_run_that_failed_on_its_key_outranks_a_present_key():
    tone, text = jjp.key_badge({"dongle_present": "1"},
                               ("Wrong key for this game", "hint"))
    assert tone == "bad" and text == "Wrong key for this game."


def test_a_network_key_is_green_when_offered_and_red_when_unreachable():
    on = {"dongle_present": "0", "key_remote": "offered", "key_remote_where": "shop-pc"}
    assert jjp.key_badge(on) == (
        "ok", "Key ready: shop-pc is free. Start borrows it.")
    off = dict(on, key_remote="unreachable")
    assert jjp.key_badge(off)[0] == "bad"


def test_before_the_first_poll_there_is_no_mark():
    assert jjp.key_badge({})[0] == ""


def test_the_card_draws_the_key_picture_with_its_mark():
    js = open(os.path.join(ROOT, "pinball_decryptor", "webui", "static", "js",
                           "tabs", "emulate_jjp.js"), encoding="utf-8").read()
    assert "/static/img/security_key.png" in js and "emu-keymark" in js
    tab = open(os.path.join(ROOT, "pinball_decryptor", "webui", "tabs",
                            "emulate_jjp.py"), encoding="utf-8").read()
    assert "jjp.key_badge(" in tab and "key_tone=key_tone" in tab


@pytest.mark.skipif(sys.platform == "win32" or not shutil.which("bash"),
                    reason="runs padpath.sh in a POSIX shell")
def test_a_game_whose_root_link_is_unreadable_counts_by_its_process_group(tmp_path):
    proc = tmp_path / "proc"
    # 11: the game, in the run's group 10, root link unreadable (no link).
    # 12: a game in some other group, also unreadable - not ours.
    # 13: a zombie in our group - never counted.
    for pid, state, pgrp in ((11, "S", 10), (12, "S", 99), (13, "Z", 10)):
        (proc / str(pid)).mkdir(parents=True)
        (proc / str(pid) / "stat").write_text("%d (game) %s 1 %d 0\n" % (pid, state, pgrp))
    pidfile = tmp_path / "jjp_game.pid"
    pidfile.write_text("10\n")
    stub = tmp_path / "bin"
    stub.mkdir()
    (stub / "pgrep").write_text("#!/bin/sh\nprintf '11\\n12\\n13\\n'\n")
    os.chmod(stub / "pgrep", 0o755)
    env = dict(os.environ, PATH="%s:%s" % (stub, os.environ.get("PATH", "")),
               JJP_PROC=str(proc), JJP_PID_FILE=str(pidfile))
    out = subprocess.run(["bash", "-c", '. "$1" >/dev/null 2>&1; jjp_rig_pids game; '
                          'echo "n=$(jjp_game_count)"', "x", PADPATH],
                         env=env, capture_output=True, text=True, timeout=30).stdout
    assert out.split() == ["11", "n=1"]


def test_the_tab_stops_the_run_when_the_playfield_window_asks():
    src = open(os.path.join(ROOT, "pinball_decryptor", "webui", "tabs",
                            "emulate_jjp.py"), encoding="utf-8").read()
    i = src.index('info.get("stop_req") == "1"')
    assert "self._stop_async()" in src[i:i + 400] and "self._last_up" in src[i:i + 200]
