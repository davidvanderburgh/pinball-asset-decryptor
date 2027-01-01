"""PAD-2736: the players' names and handicaps on a Spike 1 machine, by one more wire from the relay back to the machine's
USB serial adapter: the line on it, what the machine takes of it and when, and that without the wire nothing changes."""
import importlib.util
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import types

import pytest

from pinball_decryptor.core import phone_page, player_names
from pinball_decryptor.plugins.stern import spike1_video_modes as S1V

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
on_linux = pytest.mark.skipif(not sys.platform.startswith("linux") or not shutil.which("gcc"), reason="needs gcc on Linux")


def _relay():
    path = os.path.join(REPO, "pinball_decryptor", "resources", "score_relay", "score_relay.py")
    spec = importlib.util.spec_from_file_location("score_relay_2736", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


R = _relay()
ANSWER = {"rev": 77, "names": ["Ann", "Bøb"], "show": ["Ann", "Bob"], "levels": [3, -3]}


def told(**kw):
    return R.names_line(json.dumps(dict(ANSWER, **kw)).encode()).decode()


# ---- the line ----------------------------------------------------------------------------------------------------------
def test_the_line():
    assert R.crc16(b"123456789") == 0x29B1                  # the check value of CRC-16/CCITT-FALSE
    assert re.fullmatch(r"\nPAD1\|77\|3,-3,0,0\|Ann\|Bob\|\|\|[0-9A-F]{4}\n", told())
    none = R.names_line()
    assert none.startswith(b"\nPAD1|0|0,0,0,0|||||") and R.names_line(b"{") == R.names_line(b"[1]") == none


def test_the_line_takes_nothing_the_display_or_the_line_cannot_have():
    got = told(show=["A|B\n", "x" * 40, 7, "é"], levels=[9, -9, "2", None]).strip("\n").split("|")
    assert got[2:7] == ["3,-3,0,0", "AB", "x" * 24, "", ""]
    assert len(told(show=["W" * 40] * 4, rev=2 ** 31 - 1)) < 160           # s1_names.h HEAR_LINE


# ---- the relay ---------------------------------------------------------------------------------------------------------
def line(**kw):
    return json.dumps(dict({"source": "PAD score feed", "event": "score", "scores": [1]}, **kw)).encode() + b"\n"


def test_a_machine_that_cannot_hear_is_never_written_to():
    """A SAM, and a Spike 1 card written before this."""
    wire, posts = [], []
    r = R.Relay("u", post=lambda *a: posts.append(a) or True, say=lambda *_: None, tell=wire.append)
    r.take(line(event="game_start") + line(hears=5))
    assert r.step(0) and r.step(0) and not wire and [len(p) for p in posts] == [2, 2]


def test_the_relay_says_hello_and_then_passes_on_the_names():
    wire, posts = [], []
    r = R.Relay("u", post=lambda *a: posts.append(a[2:]) or json.dumps(ANSWER).encode(), say=lambda *_: None, tell=wire.append)
    r.take(line(event="game_start", hears=""))
    assert wire == [R.names_line()] and r.step(0) and posts == [()] and len(wire) == 1      # asks for no names it cannot pass on
    r.take(line(hears="levels"))
    assert r.step(0) and posts[1] == ("levels",) and wire[1].decode() == told()


def test_an_app_with_no_names_clears_them_and_a_refusal_says_nothing():
    wire, answers = [], [b"", False]
    r = R.Relay("u", post=lambda *a: answers.pop(0), say=lambda *_: None, tell=wire.append)
    r.take(line(hears="names"))
    assert r.step(0) and wire == [R.names_line()]
    r.take(line(hears="names"))
    assert not r.step(1) and len(wire) == 1


@pytest.mark.parametrize("answer, got", [
    (b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\n{}", b"{}"), (b"HTTP/1.0 204 No Content\r\n\r\n", b""),
    (b"HTTP/1.1 200 OK\r\nContent-Length: 9\r\n\r\n{}", b""), (b"HTTP/1.1 200 OK\r\nContent-Length: x\r\n\r\n{}", b""),
    (b"HTTP/1.1 200 OK\r\nContent-Length: 99999\r\n\r\n{}", b""), (b"HTTP/1.1 500 No\r\n\r\n", False)])
def test_the_answer_is_read_and_a_bad_one_never_sends_the_report_again(answer, got):
    seen, srv = [], socket.create_server(("127.0.0.1", 0))

    def serve():
        c, _ = srv.accept()
        with c:
            seen.append(c.recv(4096))
            c.sendall(answer)
    t = threading.Thread(target=serve, daemon=True)
    t.start()
    with srv:
        assert R.post("http://127.0.0.1:%d/scores" % srv.getsockname()[1], b"{}", "levels") == got
    t.join(5)
    assert b"\r\nX-PAD-Names: plain\r\nX-PAD-Levels: 1\r\nContent-Length: 2\r\n" in seen[0]


# ---- the machine -------------------------------------------------------------------------------------------------------
@pytest.fixture(scope="module")
def machine(tmp_path_factory):
    exe = str(tmp_path_factory.mktemp("names") / "harness")
    subprocess.run(["gcc", "-O1", "-Wall", "-Wextra", "-Werror", "-Wno-unused-function", "-fsanitize=address,undefined",
                    "-DS1_FEED_LIVE=1", "-DS1_NAMES=1",
                    "-I", os.path.join(REPO, "tools", "padvm", "s1"), "-o", exe,
                    os.path.join(REPO, "tests", "s1_feed_harness.c"), "-lutil"], check=True)
    return lambda *words: subprocess.run([exe, *words], check=True, capture_output=True, text=True, timeout=60).stdout


def lines(out):
    return [json.loads(x) for x in re.findall(r"^(\{.*\})$", out, re.M)]


START = ("plug", "named=1", "s=0,0", "start", "t100")
HELLO = "hear=" + R.names_line().decode()


@on_linux
def test_without_the_wire_the_machine_only_says_it_has_not_heard(machine):
    out = machine(*START, "s=5,0", "t3000", "over", "t200", "read", "levels")
    assert [d.get("hears") for d in lines(out)] == ["", "", None, ""]
    assert "LEVELS 0 0 0 0" in out and "names" not in out


@on_linux
def test_the_hello_makes_it_ask_at_once_and_the_names_come(machine):
    out = machine(*START, "read", HELLO, "t50", "read", "hear=" + told(), "t50", "levels", "banner", "up=2", "t50", "banner", "t3600", "banner")
    assert [(d["event"], d["hears"]) for d in lines(out)] == [("game_start", ""), ("score", "levels")]
    assert "LEVELS 3 -3 0 0" in out and re.findall("BANNER (.*)", out) == ["Ann", "Bob", ""]


@on_linux
def test_a_card_without_the_handicap_option_takes_names_only(machine):
    out = machine(*START, "named=0", HELLO, "t50", "hear=" + told(), "t50", "read", "levels", "banner")
    assert lines(out)[-1]["hears"] == "names" and "LEVELS 0 0 0 0" in out and "BANNER Ann" in out


@on_linux
def test_a_new_game_has_its_own_names(machine):
    out = machine(*START, "hear=" + told(), "t50", "over", "t2000", "levels", "read", "start", "t50", "read", "levels", "banner",
                  "hear=" + told(), "t50", "levels")
    assert re.findall("LEVELS (.*)", out) == ["0 0 0 0", "0 0 0 0", "3 -3 0 0"] and "BANNER \n" in out
    assert [(d.get("event"), d["hears"]) for d in lines(out)][-1] == ("game_start", "levels")


@on_linux
def test_a_wire_that_went_dead_is_noticed(machine):
    out = machine(*START, "hear=" + told(), "t50", "over", "t2000", "read", "start", "t50", "over", "t2000", "read", "start", "t50", "read")
    starts = [d["hears"] for d in lines(out) if d.get("event") == "game_start"]
    assert starts == ["", "levels", ""]


@on_linux
def test_noise_on_the_wire_does_nothing(machine):
    good = told()
    bad = [good[:-4] + "\n", good.replace("3,-3", "4,-3"), good.replace("Ann", "Amn"), good.replace("PAD1", "PAD2"), "\nPAD1|\n",
           "\n" + "x" * 5000 + "\n", "\n|||||||||||||\n", "\x7f\x01PAD1", good[:20], "\n0000\n"]

    def signed(body):
        return "\n%s%04X\n" % (body, R.crc16(body.encode()))
    # a right sum over something the relay never says
    bad += [signed(b) for b in ("PAD1|", "PAD1|1|", "PAD1|1|0,0,0|a|b|c|d|", "PAD1|1|5,0,0,0|a|b|c|d|", "PAD1|1|0,0,0,0|a|b|c|",
                                "PAD1|1|0,0,0,0|a|b|c|d|e|", "PAD1|1|0,0,0,0|%s|b|c|d|" % ("n" * 25), "PAD1|1|-", "PAD1|1|0,0,0,0|a|b|c|d")]
    words = [w for b in bad for w in ("hear=" + b, "t1500")]
    out = machine(*START, *words, "levels", "read")
    assert "LEVELS 0 0 0 0" in out and {d["hears"] for d in lines(out)} == {""}
    assert "LEVELS 3 -3 0 0" in machine(*START, *words, "hear=" + good, "t500", "levels")         # and the next good line is taken


@on_linux
def test_the_wire_and_the_apps_own_server(machine):
    """The machine's lines through the relay to the real phone page server, and its answers back down the wire."""
    book = player_names.Book(speak=lambda names: {n: b"" for n in names})
    posts = []
    hub = types.SimpleNamespace(names_for=lambda _a, _g, plain=False, levels=False:
                                book.answer(["Ann", "Zoë"], plain, [2, -1] if levels else ()))
    board = phone_page.ScoreBoard()

    def post(_u, body, hear=""):
        doc = json.loads(body)
        posts.append(doc.get("event"))
        answer = hub.names_for("1", doc["game"], True, hear == "levels") if hear else None
        assert board.take("1", doc, (answer or {}).get("names") or (), bool(hear), hear == "levels")
        return json.dumps(answer).encode() if hear else True
    wire = []
    r = R.Relay("u", post=post, say=lambda *_: None, tell=wire.append)
    out = machine(*START, "read")
    r.take("\n".join(json.dumps(d) for d in lines(out)).encode() + b"\n")
    while r.step(0):
        pass
    words = [*START, "read", "hear=" + wire[0].decode(), "t50", "read"]
    r.take((json.dumps(lines(machine(*words))[-1]) + "\n").encode())
    assert r.step(0) and board.all()[0]["levels"]
    assert "LEVELS 2 -1 0 0" in machine(*words, "hear=" + wire[-1].decode(), "t50", "levels")


# ---- the build ---------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("live, panel, want", [(True, 1, 1), (False, 1, 0), (True, 0, 0)])
def test_the_names_come_with_the_live_feed(live, panel, want):
    wire = S1V.NO_WIRING
    text = S1V.data_header("x", "X", b"", b"", 0, [], (1, 0), wire, {"panel": panel}, feed={"live": live, "game": "G", "port": "p"})
    assert "#define S1_NAMES %d\n" % want in text
