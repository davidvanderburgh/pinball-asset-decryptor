"""PAD-2575: the score feed on Stern Spike 1. The machine has no networking, so each game's scores leave by a USB serial
adapter as the same JSON a Spike 2 machine posts, and a relay program posts them to the owner's server."""
import ast
import http.server
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import types

import pytest

from pinball_decryptor.plugins.stern import score_feed as SF
from pinball_decryptor.plugins.stern import spike1_score_feed as F
from pinball_decryptor.plugins.stern import spike1_video_modes as S1V

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
S1 = os.path.join(REPO, "tools", "padvm", "s1")


# ---- the machine's code ----------------------------------------------------------------------------------------------
on_linux = pytest.mark.skipif(not sys.platform.startswith("linux") or not shutil.which("gcc"), reason="needs gcc on Linux")


@pytest.fixture(scope="module", params=[0, 1], ids=["64-bit scores", "32-bit scores"])
def machine(request, tmp_path_factory):
    exe = str(tmp_path_factory.mktemp("feed") / "harness")
    subprocess.run(["gcc", "-O1", "-Wall", "-Werror", "-Wno-unused-function", "-DS1_SCORE32=%d" % request.param, "-I", S1,
                    "-o", exe, os.path.join(REPO, "tests", "s1_feed_harness.c"), "-lutil"], check=True)
    return lambda *words: subprocess.run([exe, *words], check=True, capture_output=True, text=True, timeout=60).stdout


@on_linux
def test_a_game_is_one_line_of_the_spike_2_message(machine):
    out = machine("plug", "t100", "s=1234567890,50", "over", "t100", "read", "port", "t1500", "port")
    line = re.search(r"OUT \n(.*)\n<", out).group(1)
    got = json.loads(line)
    assert isinstance(got.pop("time"), int)
    assert got == {"source": "PAD score feed", "game": "Test Game LE 1.00", "port": "test_le 1.00", "game_number": 1,
                   "game_type": None, "challenge": None, "players": 2, "scores": [1234567890, 50],
                   "insider": [None, None]}
    assert "game 1 sent" in out
    assert re.findall("PORT (.*)", out) == ["open", "shut"]


@on_linux
def test_the_fields_and_their_order_are_the_spike_2_runtimes(machine):
    out = machine("plug", "s=7", "over", "t100", "read")
    ours = list(json.loads(re.search(r"\n(\{.*\})\n", out).group(1)))
    with open(os.path.join(REPO, "tools", "spike2_emu", "modes", "sdk", "pad_mode_runtime.c"), encoding="utf-8") as f:
        src = f.read()
    body = src[src.index("static unsigned feed_json("):]
    body = body[:body.index("\n}")]
    theirs = [k for k in dict.fromkeys(re.findall(r'\\"(\w+)\\":', body)) if k in ours]
    assert theirs == ours


@on_linux
def test_no_adapter_is_given_up_after_three_tries_and_the_next_game_is_sent(machine):
    out = machine("s=5", "over", "t30000", "port", "plug", "s=6", "over", "t100", "read")
    assert out.count("game 1 not sent, no USB serial adapter") == 1
    assert '"game_number":2' in out and '"scores":[6]' in out and "game 2 sent" in out


@on_linux
def test_an_adapter_that_takes_nothing_or_is_pulled_out_never_waits(machine):
    out = machine("plug", "fill", "s=5", "over", "t60000", "port")
    assert out.count("game 1 not sent") == 1 and "PORT shut" in out
    out = machine("plug", "fill", "s=5", "over", "t2000", "pull", "t60000", "port")
    assert out.count("game 1 not sent") == 1 and "PORT shut" in out


@on_linux
def test_an_adapter_plugged_back_in_gets_the_whole_line(machine):
    out = machine("s=5", "over", "t3000", "plug", "t9000", "read")
    assert json.loads(re.search(r"OUT \n(.*)\n<", out).group(1))["scores"] == [5]


@on_linux
def test_games_waiting_for_an_adapter_stop_at_eight(machine):
    out = machine("s=1", *["over"] * 10)
    assert out.count("dropped, too many are waiting") == 2


# ---- the build -------------------------------------------------------------------------------------------------------
def test_the_runtime_is_unchanged_with_the_tick_off():
    with open(os.path.join(S1, "padvm_s1.c"), encoding="utf-8") as f:
        src = f.read()
    assert re.search(r"#ifndef S1_SCOREFEED.*\n#define S1_SCOREFEED 0\n", src)
    out, depth = [], 0
    for line in src.splitlines():
        if line.startswith(("#if S1_SCOREFEED", "#if S1_FEED_INITIALS", "#if S1_FEED_LIVE")):       # the second only comes with the first
            depth = 1
        elif depth:
            depth += line.startswith("#if")
            depth -= line.startswith("#endif")
        else:
            out.append(line)
    assert "feed_" not in "\n".join(out)


def test_kiss_and_transformers_are_refused():
    assert F.title_refusal("kiss_le") == F.NO_KISS
    assert F.title_refusal("transformers_pin") == F.NO_EARLY
    for t in ("ghostbusters_le", "got_le", "wn", "wwe_le", "can_crusher", "primus"):
        assert not F.title_refusal(t), t


def project(tmp_path, on=True, url="http://10.0.0.9:8080/scores", card="ghostbusters_le-1_17.iso"):
    proj = tmp_path / "proj"
    proj.mkdir()
    (tmp_path / card).write_bytes(b"")
    (proj / ".extract_source.json").write_text(json.dumps({"input_path": str(tmp_path / card), "input_name": card}))
    F.save(str(proj), on, url)
    return str(proj)


def test_the_tick_alone_is_something_to_write(tmp_path, monkeypatch):
    monkeypatch.setattr(S1V, "card_program", lambda path: (b"GAME", "ghostbusters_le", "", False))
    monkeypatch.setattr(S1V, "_is_grown", lambda game: False)
    monkeypatch.setattr(S1V, "variant", lambda *a, **k: {"feed": True})
    from pinball_decryptor.plugins.stern import spike1_early
    monkeypatch.setattr(spike1_early, "is_early", lambda path: False)
    proj = project(tmp_path)
    assert F.wanted(proj)
    plan = S1V.plan(str(tmp_path / "ghostbusters_le-1_17.iso"), proj)
    assert plan and plan["feed"]


def test_no_tick_is_nothing_to_write(tmp_path):
    plan = S1V.plan(str(tmp_path / "ghostbusters_le-1_17.iso"), project(tmp_path, on=False))
    assert not plan or not plan.get("feed")


# ---- the relay -------------------------------------------------------------------------------------------------------
def load(path):
    spec = importlib.util.spec_from_file_location("score_relay_t", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


LINE = (b'{"source":"PAD score feed","game":"G","port":"g 1","game_number":1,"game_type":null,"challenge":null,'
        b'"time":null,"players":1,"scores":[10],"insider":[null]}')


@pytest.fixture
def relay_mod(tmp_path):
    F.save_relay(str(tmp_path / "score_relay"), "http://10.0.0.9:8080/scores")
    return load(str(tmp_path / "score_relay" / "score_relay.py"))


def test_the_saved_relay_has_the_address_and_the_readme(tmp_path, relay_mod):
    assert relay_mod.URL == "http://10.0.0.9:8080/scores"
    readme = (tmp_path / "score_relay" / "README.md").read_text(encoding="utf-8")
    assert "FT232R" in readme and "3.3 V" in readme and "GND" in readme


@pytest.mark.parametrize("bad", ['http://a/"\nimport os\n"', "https://a/b", ""])
def test_an_address_the_relay_cannot_use_leaves_the_example_in(tmp_path, bad):
    F.save_relay(str(tmp_path / "r"), bad)
    assert load(str(tmp_path / "r" / "score_relay.py")).URL == F.PLACEHOLDER


def test_the_relay_takes_a_line_in_pieces_and_skips_noise(relay_mod):
    sent = []
    r = relay_mod.Relay("u", post=lambda u, b: sent.append(b) or True, say=lambda *_: None)
    r.take(b"\xff\xfe{half\n")
    r.take(b"\n" + LINE[:30])
    assert not r.step(0)
    r.take(LINE[30:] + b"\n")
    assert r.step(0) and sent == [LINE]
    r.take(b"x" * 5000)
    assert r.buf == b""


def test_the_relay_keeps_reports_while_the_server_is_away(relay_mod):
    up, sent = [False], []

    def post(_u, body):
        if not up[0]:
            raise OSError("no route")
        sent.append(json.loads(body)["game_number"])
        return True
    r = relay_mod.Relay("u", post=post, say=lambda *_: None)
    for n in range(1, 26):
        r.take(LINE.replace(b'"game_number":1', b'"game_number":%d' % n) + b"\n")
    assert not r.step(0)
    up[0] = True
    assert not r.step(5)                              # not before the retry time
    while r.step(20):
        pass
    assert sent == list(range(6, 26))                 # the last 20, in order


def test_the_relay_posts_the_line_untouched(relay_mod):
    got, codes = [], [500, 204]

    class H(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            got.append((self.path, self.headers["Content-Type"], self.rfile.read(int(self.headers["Content-Length"]))))
            self.send_response(codes.pop(0))
            self.end_headers()

        def log_message(self, *a):
            pass
    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        url = "http://127.0.0.1:%d/scores" % srv.server_port
        assert relay_mod.post(url, LINE) is False
        assert relay_mod.post(url, LINE) is True
    finally:
        srv.shutdown()
        srv.server_close()
    assert got == [("/scores", "application/json", LINE)] * 2


def test_the_relay_opens_an_esp32s_port_and_joins_the_wifi(relay_mod, monkeypatch):
    seen = []

    class UART:
        def __init__(self, n, **kw):
            seen.append(kw)

        def read(self):
            return None

        def write(self, data):
            seen.append(data)

    class WLAN:
        def __init__(self, _i):
            self.up = False

        def active(self, _x):
            pass

        def isconnected(self):
            return self.up

        def ifconfig(self):
            return ("10.0.0.5",)

        def disconnect(self):
            pass

        def connect(self, *a):
            seen.append(a)
            self.up = True
    monkeypatch.setitem(sys.modules, "machine", types.SimpleNamespace(UART=UART))
    monkeypatch.setitem(sys.modules, "network", types.SimpleNamespace(WLAN=WLAN, STA_IF=0))
    monkeypatch.setattr(relay_mod, "WIFI_NAME", "home")
    monkeypatch.setattr(relay_mod, "WIFI_PASSWORD", "pw")
    read, write, online, _light = relay_mod.open_esp32()
    assert seen[0]["tx"] == relay_mod.TX_PIN and write
    assert read() == b"" and seen[0]["baudrate"] == 115200 and seen[0]["rx"] == relay_mod.RX_PIN
    assert online() is False and seen[1] == ("home", "pw")
    assert online() is True


def test_the_relay_takes_an_esp8266s_one_port_from_the_console(relay_mod, monkeypatch):
    seen, up = [], [False]

    class Pin:
        OUT = 1

        def __init__(self, n, _mode=None):
            self.n, self.v = n, 1

        def value(self, *a):
            if a:
                self.v = a[0]
                seen.append(("led", self.v))
            return self.v

    def uart(n, tx, rx, **kw):
        seen.append(("uart", n, tx.n, rx.n, kw["baudrate"]))
        return types.SimpleNamespace(read=lambda: None, write=lambda _b: None)
    wlan = types.SimpleNamespace(active=lambda _x: None, isconnected=lambda: up[0], ifconfig=lambda: ("10.0.0.5",),
                                 disconnect=lambda: None, connect=lambda *a: None)
    monkeypatch.setitem(sys.modules, "machine", types.SimpleNamespace(UART=uart, Pin=Pin))
    monkeypatch.setitem(sys.modules, "network", types.SimpleNamespace(WLAN=lambda _i: wlan, STA_IF=0))
    monkeypatch.setattr(os, "dupterm", lambda *a: seen.append(("dupterm",) + a), raising=False)
    # the relay's own clock, never time.sleep itself: a thread an earlier test left polling would spin on it, filling
    # `seen` until the Linux runner was out of memory (PAD-2674)
    monkeypatch.setattr(relay_mod, "time", types.SimpleNamespace(time=time.time, sleep=lambda s: seen.append(("wait", s))))
    read, _write, online, light = relay_mod.open_esp8266()
    assert seen == [("wait", 5), ("dupterm", None, 1), ("uart", 0, 15, 13, 115200)]
    del seen[:]
    assert read() == b"" and online() is False
    for well in (False, False, True, True):
        light(well)
    assert seen == [("led", 0), ("led", 1), ("led", 0), ("led", 0)]          # blinks, then stays lit


def test_the_relay_uses_nothing_an_esp8266s_micropython_leaves_out():
    path = os.path.join(REPO, "pinball_decryptor", "resources", "score_relay", "score_relay.py")
    with open(path, encoding="utf-8") as f:
        names = {n.attr for n in ast.walk(ast.parse(f.read())) if isinstance(n, ast.Attribute)}
    assert not names & {"partition", "rpartition", "splitlines", "center"}


# ---- the app ---------------------------------------------------------------------------------------------------------
def test_the_relay_and_the_runtime_ship_in_every_package():
    assert os.path.isfile(os.path.join(REPO, "pinball_decryptor", "resources", "score_relay", "score_relay.py"))
    assert os.path.isfile(os.path.join(REPO, "pinball_decryptor", "resources", "score_relay", "README.md"))
    assert os.path.isfile(os.path.join(S1, "s1_scorefeed.h"))
    with open(os.path.join(REPO, "installer", "pinball_decryptor.iss"), encoding="utf-8", errors="replace") as f:
        iss = f.read()
    assert "pinball_decryptor\\*" in iss and "tools\\padvm\\*" in iss


def test_the_page_shows_the_feed_and_saves_the_relay(tmp_path, monkeypatch):
    from tests.webui_harness import web_app
    proj = project(tmp_path)
    with web_app(tmp_path, mfr="stern") as w:
        w.run(w.window.set_era, "spike1")
        w.run(w.window.write_assets_var.set, proj)
        w.call('ui.select_tab', 'network')
        n, s = w.state("network"), w.state("modes")
        assert n["spike1"] is True and "no networking" in n["intro"] and not n["online_missing"]
        assert s["feed_on"] is True and s["feed_serial"] is True and s["feed_url"] == "http://10.0.0.9:8080/scores"
        monkeypatch.setattr(w.window, "ask_folder", lambda *a, **k: str(tmp_path))
        assert w.run(w.window.service("modes").save_score_relay)
    assert load(str(tmp_path / "score_relay" / "score_relay.py")).URL == "http://10.0.0.9:8080/scores"


def test_the_page_says_why_kiss_cannot(tmp_path):
    from tests.webui_harness import web_app
    proj = project(tmp_path, card="KISS_LE-1_41_0.iso")
    with web_app(tmp_path, mfr="stern") as w:
        w.run(w.window.set_era, "spike1")
        w.run(w.window.write_assets_var.set, proj)
        w.call('ui.select_tab', 'network')
        assert w.state("network")["online_missing"] == F.NO_KISS


def test_the_contract_shows_the_message_the_machine_sends():
    doc = F.contract("http://10.0.0.9:8080/scores")
    assert doc["live"] is None and list(json.loads(doc["body"])) == [f[0] for f in F.FIELDS]
    assert set(json.loads(doc["body"])) <= set(json.loads(SF.contract("http://10.0.0.9:8080/scores")["body"]))
