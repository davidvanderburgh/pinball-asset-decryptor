"""PAD-2669: a Spike 1 machine that follows its game live (the "Also during the game" tick): what it sends, that a
finished game's report never waits for or loses its place to a live line, and what the relay does with old news."""
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys

import pytest

from pinball_decryptor.core import topper as T
from pinball_decryptor.core.phone_page import ScoreBoard
from pinball_decryptor.plugins.stern import spike1_score_feed as F, spike1_video_modes as S1V

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
on_linux = pytest.mark.skipif(not sys.platform.startswith("linux") or not shutil.which("gcc"), reason="needs gcc on Linux")


@pytest.fixture(scope="module", params=[0, 1], ids=["64-bit scores", "32-bit scores"])
def machine(request, tmp_path_factory):
    exe = str(tmp_path_factory.mktemp("feed") / "harness")
    subprocess.run(["gcc", "-O1", "-Wall", "-Werror", "-Wno-unused-function", "-DS1_FEED_LIVE=1", "-DS1_SCORE32=%d" % request.param,
                    "-I", os.path.join(REPO, "tools", "padvm", "s1"), "-o", exe,
                    os.path.join(REPO, "tests", "s1_feed_harness.c"), "-lutil"], check=True)
    return lambda *words: subprocess.run([exe, *words], check=True, capture_output=True, text=True, timeout=60).stdout


def lines(out):
    return [json.loads(x) for x in re.findall(r"^(\{.*\})$", out, re.M)]


def said(out):
    return [(d.get("event"), d.get("mode")) for d in lines(out)]


GAME = ("plug", "t100", "s=0", "start", "t100", "s=500", "mode=KAIJU \"RUSH\"", "t100", "t2100", "s=900", "t2100", "mode=", "t100", "s=1000",
        "over", "t200", "read")


@on_linux
def test_a_game_as_it_is_played(machine):
    out = machine(*GAME)
    assert said(out) == [("game_start", None), ("mode_start", 'KAIJU "RUSH"'), ("score", None), ("mode_end", 'KAIJU "RUSH"'),
                         (None, None), ("game_end", None)]
    assert all(d["source"] == "PAD score feed" and d["game_number"] == 1 and d["players"] == 1 for d in lines(out))
    assert [d["scores"] for d in lines(out)] == [[0], [500], [900], [900], [1000], [1000]]


@on_linux
def test_what_the_app_makes_of_it(machine):
    moments, board = T.Moments(), ScoreBoard()
    for doc in lines(machine(*GAME)):
        assert board.take("1", doc)
        moments.heard("1", doc)
    assert [m["what"] for m in moments.view()] == ["start", "mode", "over"]
    assert not board.all()[0]["playing"] and board.all()[0]["last"] == ["1000"]


@on_linux
def test_the_port_is_opened_once_a_game(machine):
    out = machine("plug", "s=0", "start", "t100", "t5000", "port", "s=5", "t3000", "port", "over", "t3000", "port")
    assert re.findall("PORT (.*)", out) == ["open", "open", "shut"] and out.count("opening the port") == 1


@on_linux
def test_nothing_is_sent_between_games(machine):
    assert said(machine("plug", "s=0", "t100", "s=7", "t9000", "read")) == []


@on_linux
def test_no_adapter_costs_the_report_nothing(machine):
    out = machine("s=0", "start", "t9000", "plug", "s=8", "over", "t100", "read")
    assert (None, None) in said(out) and "game 1 sent" in out
    assert out.count("not followed live") == 1              # one look at the port, not one a frame


@on_linux
def test_a_full_or_pulled_adapter_never_holds_a_report_up_for_good(machine):
    out = machine("plug", "fill", "s=0", "start", "t11000", "pull", "s=4", "over", "t1000", "plug", "t30000", "read")
    assert "not followed live" in out and "game 1 sent" in out


@on_linux
def test_a_long_name_is_cut_between_letters(machine):
    out = machine("plug", "s=0", "start", "t100", "mode=" + "é" * 50, "t100", "read")
    assert said(out)[-1] == ("mode_start", "é" * 31)


@on_linux
def test_the_reports_are_the_same_without_the_tick(tmp_path):
    exe = str(tmp_path / "h")
    subprocess.run(["gcc", "-O1", "-I", os.path.join(REPO, "tools", "padvm", "s1"), "-o", exe,
                    os.path.join(REPO, "tests", "s1_feed_harness.c"), "-lutil"], check=True)
    out = subprocess.run([exe, "plug", "s=3", "over", "t100", "read", "t2000", "port"], capture_output=True, text=True, timeout=60).stdout
    assert said(out) == [(None, None)] and "PORT shut" in out


# ---- the relay -------------------------------------------------------------------------------------------------------
@pytest.fixture
def relay():
    spec = importlib.util.spec_from_file_location("score_relay_2669", os.path.join(F.relay_dir(), "score_relay.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def line(**k):
    return json.dumps(dict({"source": "PAD score feed", "scores": [1]}, **k)).encode() + b"\n"


def test_the_relay_posts_live_lines_and_forgets_them_when_the_server_is_away(relay):
    sent, up = [], [True]
    r = relay.Relay("u", post=lambda url, body: up[0] and (sent.append(json.loads(body)) or True), say=lambda *a: None)
    r.take(line(event="game_start"))
    assert r.step(0) and sent[0]["event"] == "game_start"
    up[0] = False
    r.take(line(event="mode_start", mode="X") + line() + line(event="score"))
    assert not r.step(1)
    assert len(r.waiting) == 1                              # the report
    r.take(line(event="score"))
    assert not r.step(2) and len(r.waiting) == 1
    up[0] = True
    assert r.step(20) and "event" not in sent[-1] and not r.waiting


def test_the_players_initials_are_no_old_news(relay):
    r = relay.Relay("u", post=lambda *a: False, say=lambda *a: None)
    r.take(line(event="player_score", player=1))
    r.step(0)
    assert len(r.waiting) == 1


# ---- the tick --------------------------------------------------------------------------------------------------------
def test_it_is_off_by_default_and_reaches_the_program_when_ticked(tmp_path):
    project = str(tmp_path)
    F.save(project, True, "http://10.0.0.9:8080/scores")
    assert S1V._live(project) is False
    F.save_live(project, True)
    assert S1V._live(project) is True and F.wanted(project)
    from pinball_decryptor.webui import write_settings
    assert "during the game" in write_settings._feed_spike1(project)
