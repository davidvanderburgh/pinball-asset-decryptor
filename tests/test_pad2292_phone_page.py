"""PAD-2292: scan a code and the machine is on the phone: its scores, its screen and its buttons, on the home network
only."""
import base64
import http.client
import ipaddress
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time

import pytest

from pinball_decryptor.core import machine_scan, phone_firewall as FW, phone_page as PP, qr, remote_buttons
from pinball_decryptor.webui import phone_host as PH
from tests.webui_harness import web_app

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PHONE = os.path.join(ROOT, "pinball_decryptor", "webui", "static", "phone")
LOCAL = {"127.0.0.1": ipaddress.ip_network("127.0.0.0/8")}


def _wait(until, seconds=20):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        got = until()
        if got:
            return got
        time.sleep(0.02)
    raise AssertionError("it never came")


# ------------------------------------------------------------------------------------------------ the code
def _read_back(m):
    """The text of a code, read off its squares the way a camera's reader does (no error correction: the squares are
    exact)."""
    n = len(m)
    version = (n - 17) // 4
    bits = "".join("1" if m[8][c] else "0" for c in (0, 1, 2, 3, 4, 5, 7)) + ("1" if m[8][8] else "0")
    fmt = int(bits[:5], 2) ^ 0b10101
    masks = [lambda r, c: (r + c) % 2, lambda r, c: r % 2, lambda r, c: c % 3, lambda r, c: (r + c) % 3,
             lambda r, c: (r // 2 + c // 3) % 2, lambda r, c: r * c % 2 + r * c % 3,
             lambda r, c: (r * c % 2 + r * c % 3) % 2, lambda r, c: ((r + c) % 2 + r * c % 3) % 2]
    mask = masks[fmt & 7]
    centres = {1: [], 2: [6, 18], 3: [6, 22], 4: [6, 26], 5: [6, 30], 6: [6, 34], 7: [6, 22, 38], 8: [6, 24, 42],
               9: [6, 26, 46], 10: [6, 28, 50]}[version]

    def fixed(r, c):
        if (r < 9 and c < 9) or (r < 9 and c >= n - 8) or (r >= n - 8 and c < 9) or r == 6 or c == 6:
            return True
        if version >= 7 and ((r < 6 and c >= n - 11) or (c < 6 and r >= n - 11)):
            return True
        return any(abs(r - y) < 3 and abs(c - x) < 3 for y in centres for x in centres
                   if not ((y == 6 and x in (6, centres[-1])) or (x == 6 and y == centres[-1])))
    out, up, c = [], True, n - 1
    while c > 0:
        if c == 6:
            c -= 1
        for r in (range(n - 1, -1, -1) if up else range(n)):
            for x in (c, c - 1):
                if not fixed(r, x):
                    out.append(bool(m[r][x]) ^ (mask(r, x) == 0))
        up, c = not up, c - 2
    return fmt >> 3, [int("".join("1" if b else "0" for b in out[i:i + 8]), 2) for i in range(0, len(out) // 8 * 8, 8)]


def test_a_short_code_reads_back():
    """Versions 1 to 3 at level M are one block, so the text is there in order."""
    for text in ("a", "http://10.0.0.2", "http://192.168.1.20:8765/p#k=abcde"):
        level, words = _read_back(qr.matrix(text))
        assert level == 0                                       # M
        stream = "".join(format(w, "08b") for w in words)
        size = int(stream[4:12], 2)
        assert stream[:4] == "0100" and size == len(text)
        assert bytes(int(stream[12 + 8 * i:20 + 8 * i], 2) for i in range(size)).decode() == text


def test_the_error_words_are_the_standards_own():
    # ISO/IEC 18004's worked example, "HELLO WORLD" at 1-M
    data = [32, 91, 11, 120, 209, 114, 220, 77, 67, 64, 236, 17, 236, 17, 236, 17]
    assert list(qr.error_bytes(data, 10)) == [196, 35, 39, 119, 235, 215, 231, 226, 93, 23]


def test_the_drawing_has_its_white_edge():
    link = "http://192.168.100.200:8765/p#k=" + PP.new_key()
    m, drawn = qr.matrix(link), qr.svg_path(link)
    assert drawn["size"] == len(m) + 8
    dark = set()
    for x, y, w in re.findall(r"M(\d+) (\d+)h(\d+)v1h-\d+z", drawn["path"]):
        dark |= {(int(y) - 4, int(x) - 4 + i) for i in range(int(w))}
    assert dark == {(r, c) for r, row in enumerate(m) for c, on in enumerate(row) if on}


# ------------------------------------------------------------------------------------------------ the scores
def _post(event=None, **kw):
    doc = {"source": "PAD score feed", "game": "Godzilla LE", "game_number": 7, "scores": [1200, 0], "players": 2}
    if event:
        doc["event"] = event
    doc.update(kw)
    return doc


def test_a_game_from_start_to_end():
    now = [100.0]
    b = PP.ScoreBoard(clock=lambda: now[0])
    assert b.view() is None
    assert b.take("10.0.0.5", _post("game_start", scores=[0], players=1, player=1, ball=1))
    b.take("10.0.0.5", _post("player_up", player=2, ball=1))
    b.take("10.0.0.5", _post("mode_start", mode="Kaiju <b>Battle</b>"))
    v = b.view()
    assert v["playing"] and v["scores"] == ["1200", "0"] and (v["player"], v["ball"]) == (2, 1)
    assert v["modes"] == ["Kaiju <b>Battle</b>"]                # drawn as text by the page
    b.take("10.0.0.5", _post("mode_end", mode="Kaiju <b>Battle</b>", scores=[2 ** 60 + 1, 5]))
    assert b.view()["scores"][0] == str(2 ** 60 + 1) and b.view()["modes"] == []
    b.take("10.0.0.5", _post("game_end", scores=[9000, 5]))
    b.take("10.0.0.5", _post(scores=[9000, 5]))                 # the finished game's report
    v = b.view()
    assert not v["playing"] and v["last"] == ["9000", "5"] and v["player"] == 0


def test_a_machine_switched_off_mid_game_stops_playing():
    now = [0.0]
    b = PP.ScoreBoard(clock=lambda: now[0])
    b.take("10.0.0.5", _post("game_start"))
    now[0] = PP.GAME_SILENT + 1
    assert not b.view()["playing"]


def test_the_apps_own_machine_comes_first():
    b = PP.ScoreBoard()
    b.take("10.0.0.5", _post("score", game="Mine"))
    b.take("10.0.0.6", _post("score", game="The other"))
    assert b.view("10.0.0.5")["game"] == "Mine" and b.view("10.9.9.9")["game"] == "The other"


@pytest.mark.parametrize("doc", [
    {}, {"source": "someone"}, {"source": "PAD score feed"}, {"source": "PAD score feed", "scores": "1"},
    {"source": "PAD score feed", "scores": [-1]}, {"source": "PAD score feed", "scores": [True]},
    {"source": "PAD score feed", "scores": [1] * 9}, [1]])
def test_a_post_that_is_no_report_is_refused(doc):
    b = PP.ScoreBoard()
    assert b.take("10.0.0.5", doc) is False and b.view() is None


def test_junk_fields_are_left_out():
    b = PP.ScoreBoard()
    assert b.take("10.0.0.5", _post("score", player="x", ball=-3, game={"a": 1}, mode=["x"], players=900))
    v = b.view()
    assert v["game"] == "" and v["player"] == 0 and v["ball"] == 0
    for i in range(40):                                         # nobody can fill the memory
        b.take("10.0.1.%d" % i, _post("score"))
    assert len(b._games) <= b.MOST_MACHINES


# ------------------------------------------------------------------------------------------------ who watches
def test_a_phone_that_goes_quiet_ends_the_live_view():
    now, log = [0.0], []
    v = PP.Viewers(lambda: log.append("start") or "", lambda: log.append("stop"), clock=lambda: now[0])
    a, b = v.open()[0], v.open()[0]
    now[0] = PP.VIEWER_LEASE - 1
    assert v.touch(a)
    now[0] = PP.VIEWER_LEASE + 1
    v.sweep()
    assert v.count() == 1 and not v.touch(b) and "stop" not in log
    v.close(a)
    v.close(a)
    assert log.count("stop") == 1


def test_a_refused_view_and_a_full_house():
    v = PP.Viewers(lambda: "not now", lambda: None)
    assert v.open() == ("", "not now") and v.count() == 0
    v = PP.Viewers(lambda: "", lambda: None)
    assert all(v.open()[0] for _ in range(PP.MOST_VIEWERS)) and v.open() == ("", PP.TOO_MANY)


# ------------------------------------------------------------------------------------------------ the server
class Hub:
    KEY = "k" * 22
    def __init__(self):
        self.pressed, self.watching, self.ticks = [], 0, 0

    def key(self):
        return self.KEY

    def phone_on(self):
        return True

    def alerts_on(self):
        return False

    def league_on(self):
        return False

    def live_on(self):
        return False

    def chat_on(self):
        return False

    def score_posted(self, address, doc):
        pass

    def names_for(self, address, game, plain=False, levels=False):
        return None

    def type_names(self, names):
        return names

    def voice(self, rev, player):
        return b""

    def state(self):
        return {"title": "Godzilla"}

    def press(self, name, sure=False):
        self.pressed.append(name)
        return ("" if name != "back" else "no"), False

    def watch(self):
        self.watching += 1
        return ""

    def unwatch(self):
        self.watching -= 1

    def frame(self, after, timeout):
        return (5, b"\xff\xd8pic", None) if after < 5 else (5, None, None) if after == 5 else (0, None, "over")

    def page_text(self):
        return {"lang": "de", "words": {"Scores": "</script><b>"}}

    def ticked(self):
        self.ticks += 1


@pytest.fixture
def served():
    hub = Hub()
    server = PP.PhoneServer(hub, port=0, bind="127.0.0.1", home=PP._Home(read=lambda: dict(LOCAL))).start()
    yield hub, server
    server.close()


def _ask(server, method, path, body=None, key=Hub.KEY, **headers):
    c = http.client.HTTPConnection("127.0.0.1", server.port, timeout=10)
    head = {k.replace("_", "-"): v for k, v in headers.items()}
    if key:
        head[PP.KEY_HEADER] = key
    if isinstance(body, (dict, list)):
        body = json.dumps(body)
    try:
        c.request(method, path, body, head)
        r = c.getresponse()
        return r.status, r.read(), r.headers
    finally:
        c.close()


def test_the_page_opens_without_the_key_and_holds_nothing(served):
    _hub, server = served
    code, body, head = _ask(server, "GET", "/p", key=None)
    text = body.decode("utf-8")
    assert code == 200 and 'lang="de"' in text and "</script><b>" not in text and Hub.KEY not in text
    assert "default-src 'none'" in head["Content-Security-Policy"] and head["Cache-Control"] == "no-store"
    assert _ask(server, "GET", "/", key=None)[2]["Location"] == "/p"
    assert _ask(server, "GET", "/p/phone.js", key=None)[0] == 200
    assert _ask(server, "GET", "/p/phone.css", key=None)[0] == 200


@pytest.mark.parametrize("method,path,body", [
    ("GET", "/p/state", None), ("GET", "/p/screen?view=x", None), ("POST", "/p/press", {"name": "plus"}),
    ("POST", "/p/screen/open", {}), ("POST", "/p/screen/close", {})])
def test_nothing_else_answers_without_the_key(served, method, path, body):
    hub, server = served
    for key in (None, "x" * 22, Hub.KEY[:-1]):
        assert _ask(server, method, path, body, key=key)[0] == 403
    assert not hub.pressed and not hub.watching and server.phones() == 0


def test_the_key_opens_it(served):
    hub, server = served
    assert json.loads(_ask(server, "GET", "/p/state")[1]) == {"title": "Godzilla"}
    assert server.phones() == 1
    assert json.loads(_ask(server, "POST", "/p/press", {"name": "plus"})[1]) == {"ok": True, "reason": "", "ask": False}
    assert json.loads(_ask(server, "POST", "/p/press", {"name": "back"})[1]) == {"ok": False, "reason": "no", "ask": False}
    for bad in ({"name": "launch"}, {"name": ["plus"]}, {}):
        assert _ask(server, "POST", "/p/press", bad)[0] == 400
    assert hub.pressed == ["plus", "back"]
    server.forget_phones()
    assert server.phones() == 0


def test_the_screen_picture_by_picture(served):
    hub, server = served
    view = json.loads(_ask(server, "POST", "/p/screen/open", {})[1])["view"]
    code, body, head = _ask(server, "GET", "/p/screen?after=0&view=" + view)
    assert (code, body, head["X-Frame"]) == (200, b"\xff\xd8pic", "5")
    assert _ask(server, "GET", "/p/screen?after=5&view=" + view)[0] == 204
    code, body, _h = _ask(server, "GET", "/p/screen?after=6&view=" + view)
    assert code == 410 and json.loads(body) == {"reason": "over"} and hub.watching == 0
    assert _ask(server, "GET", "/p/screen?after=0&view=" + view)[0] == 410


def test_only_from_the_home_network(served):
    _hub, server = served
    good = "127.0.0.1:%d" % server.port
    # a web page of someone else's can't reach it through a name that points here, nor post to it
    assert _ask(server, "GET", "/p", Host="evil.example:%d" % server.port)[0] == 403
    assert _ask(server, "POST", "/scores", _post(), key=None, Origin="http://evil.example")[0] == 403
    assert _ask(server, "GET", "/p/state", Origin="http://" + good)[0] == 200
    home = PP._Home(read=lambda: {"192.168.4.162": ipaddress.ip_network("192.168.4.0/22")})
    assert home.client_ok("192.168.7.9") and home.client_ok("127.0.0.1")
    for far in ("192.168.8.1", "8.8.8.8", "10.0.0.1", "fe80::1", ""):
        assert not home.client_ok(far)
    assert home.host_ok("192.168.4.162:8765") and not home.host_ok("pad.local:8765") and not home.host_ok(None)


def test_what_a_machine_posts(served):
    _hub, server = served
    assert _ask(server, "POST", "/scores", _post("score"), key=None)[0] == 204
    assert server.board.view()["scores"] == ["1200", "0"]
    assert _ask(server, "POST", "/scores", "{", key=None)[0] == 400
    assert _ask(server, "POST", "/scores", "[" * 9000, key=None)[0] == 400
    assert _ask(server, "POST", "/scores", b"x" * (PP.MOST_BODY + 1), key=None)[0] == 413
    assert _ask(server, "POST", "/scores", "", key=None, Content_Length="-5")[0] == 400
    assert _ask(server, "GET", "/p/../../settings.json", key=None)[0] == 404
    assert _ask(server, "PUT", "/scores", "", key=None)[0] == 501


def test_as_the_machines_own_c_code_posts(served):
    """The feed's poster speaks HTTP/1.0 and hangs up after the answer."""
    _hub, server = served
    body = json.dumps(_post("ball_end", ball=2)).encode()
    with socket.create_connection(("127.0.0.1", server.port), 10) as s:
        s.sendall(b"POST /scores HTTP/1.0\r\nHost: 127.0.0.1:%d\r\nContent-Type: application/json\r\n"
                  b"Content-Length: %d\r\n\r\n" % (server.port, len(body)) + body)
        assert b" 204 " in s.recv(200)
    assert server.board.view()["ball"] == 2


def test_jjps_own_sender_reaches_the_phone(served, tmp_path):
    """The real mode runtime of a Jersey Jack game (tools/jjp_emu/jjp_feed.c), a game played to its end."""
    from tests import test_pad2101_jjp_score_feed as J
    if not sys.platform.startswith("linux") or not shutil.which("gcc"):
        pytest.skip("the harness builds with gcc on Linux")
    _hub, server = served
    exe = str(tmp_path / "jjp_feed_harness")
    subprocess.run(["gcc", "-O1", "-o", exe, J.HARNESS, "-lpthread"], check=True)
    rc, log = J._run(exe, tmp_path, "feed http://127.0.0.1:%d/scores\ntitle The Godfather 02.03\nport g 1\nlive\n"
                     % server.port, J.GAME)
    assert rc == 0 and "(HTTP 204)" in log, log
    v = server.board.view()
    assert v["game"] == "The Godfather 02.03" and v["last"] == ["4000", "2500"] and not v["playing"]


def test_the_proc_games_own_sender_reaches_the_phone(served, tmp_path, monkeypatch):
    """The real mode runtime of the P-ROC games (tools/proc_modes), during a game and after it."""
    from tests import test_pad2101_spooky_score_feed as S
    monkeypatch.setenv("PAD_MODES_LOG", str(tmp_path / "padmodes.log"))
    proc = S._load("pad_padmodes_proc_t2292", os.path.join(S.MODES, "proc", "padmodes_proc.py"))
    proc.log_file = tmp_path / "padmodes.log"
    _hub, server = served
    assert proc.make_feed(S._cfg(tmp_path, "feed http://127.0.0.1:%d/scores\ntitle Rick and Morty\nport r 1\nlive\n"
                                 % server.port)) is not None
    g = S._Game()
    rt = proc._runtime_class(S._Mode)(g, [], {})
    g.players, g.ball = [S._P()], 1
    rt.evt_game_starting()
    rt.evt_ball_starting()
    g.players[0].score = 120000
    rt.mode_tick()
    v = _wait(lambda: (server.board.view() or {}).get("scores") == ["120000"] and server.board.view())
    assert v["playing"] and v["game"] == "Rick and Morty"
    rt.evt_ball_ending()
    g.players = []
    rt.evt_game_ending()
    _wait(lambda: not server.board.view()["playing"])
    assert server.board.view()["last"] == ["120000"]


def test_the_port_is_taken(served):
    _hub, server = served
    with pytest.raises(PP.PortTaken):
        PP.PhoneServer(Hub(), port=server.port, bind="127.0.0.1")


def test_what_the_page_says_is_sent_along():
    with open(os.path.join(PHONE, "phone.js"), encoding="utf-8") as f:
        said = set(json.loads('"%s"' % s) for s in re.findall(r'\bt\("((?:[^"\\]|\\.)*)"', f.read()))
    assert said == set(PP.PAGE_TEXT) - set(PP.MOMENT_TEXT)
    with open(os.path.join(PHONE, "..", "js", "core", "moment.js"), encoding="utf-8") as f:
        js = f.read()
    assert [w for w in PP.MOMENT_TEXT if '"%s"' % w not in js] == []


# ------------------------------------------------------------------------------------------------ in the app
@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setattr(PH.PhoneHost, "port", 0)
    monkeypatch.setattr(PH.PhoneHost, "bind", "127.0.0.1")
    monkeypatch.setattr(PP, "home_networks", lambda *a: dict(LOCAL))
    monkeypatch.setattr(PP._Home.__init__, "__defaults__", (lambda: dict(LOCAL), 30.0))
    monkeypatch.setattr(machine_scan, "local_addresses", lambda: ["192.168.1.20", "10.0.0.9"])
    monkeypatch.setattr(FW, "check", lambda *a: ("closed", True))
    monkeypatch.setattr(FW, "let_in", lambda *a: True)

    class App:
        @staticmethod
        def open(**kw):
            return web_app(tmp_path, **kw)
    return App


def _phone(w):
    return w.state("network")["phone"]


def _on(w):
    w.call("network.open_sub", "phone")
    w.call("network.phone_set", True)
    return _wait(lambda: _phone(w)["link"])


def _host(w):
    return w.window.service("network").phone


def test_on_a_link_and_a_code_then_off(app, tmp_path):
    with app.open(mfr="stern") as w:
        assert _phone(w)["on"] is False and not (tmp_path / "cfg" / "phone_page.json").exists()
        link = _on(w)
        port = _host(w).server.port
        kept = json.loads((tmp_path / "cfg" / "phone_page.json").read_text())
        assert link == "http://192.168.1.20:%d/p#k=%s" % (port, kept["key"]) and kept["on"] is True
        assert _phone(w)["code"] == qr.svg_path(link) and _phone(w)["scores_to"] == "http://192.168.1.20:%d/scores" % port
        assert next(x for x in w.state("network")["subs"] if x["key"] == "phone")["on"] is True
        assert kept["key"] not in (tmp_path / "cfg" / "settings.json").read_text()
        w.call("network.phone_address", "10.0.0.9")
        assert "//10.0.0.9:" in _phone(w)["link"]
        w.call("network.phone_address", "evil.example")
        assert "//10.0.0.9:" in _phone(w)["link"]
        w.call("network.phone_new_code")
        assert _phone(w)["link"].split("#")[1] != link.split("#")[1]
        w.call("network.phone_set", False)
        assert _phone(w)["link"] == "" and _host(w).server is None
        with pytest.raises(OSError):
            socket.create_connection(("127.0.0.1", port), 1).close()


def test_it_comes_back_as_it_was_left(app, tmp_path):
    with app.open(mfr="stern") as w:
        key = _on(w).split("#")[1]
    with app.open(mfr="stern") as w:
        assert _wait(lambda: _phone(w)["link"]).split("#")[1] == key


def test_a_taken_port_is_said(app, monkeypatch):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        s.listen()
        monkeypatch.setattr(PH.PhoneHost, "port", s.getsockname()[1])
        with app.open(mfr="stern") as w:
            w.call("network.phone_set", True)
            assert _phone(w)["why"] == PH.PORT_TAKEN % s.getsockname()[1] and not _phone(w)["link"]


def test_the_firewall_note_goes_once_a_phone_is_in(app):
    with app.open(mfr="stern") as w:
        _on(w)
        _wait(lambda: _phone(w)["firewall"] == "closed" and _phone(w)["can_open"])
        host = _host(w)
        assert _ask(host.server, "GET", "/p/state", key=host.key())[0] == 200
        _wait(lambda: _phone(w)["phones"] == 1 and not _phone(w)["firewall"])


def test_what_each_maker_gets(app):
    for mfr, era, parts in (("stern", None, (True, True, True)), ("stern", "spike3", (True, True, True)),
                            ("jjp", None, (True, True, True)), ("spooky", None, (True, True, True)),
                            ("cgc", None, (True, False, True))):
        with app.open(mfr=mfr, era=era) as w:
            _on(w)
            host = _host(w)
            state = json.loads(_ask(host.server, "GET", "/p/state", key=host.key())[1])
            assert tuple(state["parts"][k] for k in ("scores", "screen", "buttons")) == parts, mfr
            assert state["scores"] is None and [b[0] for b in state["buttons"]] == [
                k for k, _l in remote_buttons.by_maker()[mfr]]


def _machine(w, address="root@192.168.1.50"):
    net = w.window.service("network")
    w.call("network.set_address", address)
    return net


def test_a_press_goes_the_way_the_apps_own_does(app, monkeypatch):
    from pinball_decryptor.core import remote_send
    did = []

    class M:
        def close(self):
            did.append("closed")
    answer = {"ok": True}
    monkeypatch.setattr(remote_send, "connect", lambda address: did.append(address) or M())
    monkeypatch.setattr(remote_buttons, "press", lambda m, name, sure=False: did.append(name) or answer)
    with app.open(mfr="stern") as w:
        _on(w)
        host = _host(w)

        def press():
            return json.loads(_ask(host.server, "POST", "/p/press", {"name": "plus"}, key=host.key())[1])
        assert press() == {"ok": False, "reason": PH.NO_MACHINE, "ask": False}
        net = _machine(w)
        assert press() == {"ok": True, "reason": "", "ask": False} and did == ["root@192.168.1.50", "plus", "closed"]
        w.drain()
        assert not net.get("buttons_busy")
        answer = {"ok": False, "reason": "The coin door is closed.", "need": ""}
        assert press() == {"ok": False, "reason": "The coin door is closed.", "ask": False}
        w.drain()
        w.run(lambda: (net.set(running=True), net.phone.refresh()))
        assert press() == {"ok": False, "reason": PH.BUSY, "ask": False}
    with app.open(mfr="jjp") as w:
        _on(w)
        _machine(w)
        del did[:]
        assert _host(w).press("plus") == ("The coin door is closed.", False) and did       # PAD-2373
        answer = {"ok": False, "reason": remote_buttons.ASK_SURE, "need": "sure"}
        assert _host(w).press("plus") == (remote_buttons.ASK_SURE, True)


# ---- one live view for the app and the phones
@pytest.fixture
def live(app, monkeypatch):
    """The Network tab with its live view's worker taken out."""
    from pinball_decryptor.webui.tabs import network as NW
    made = []
    monkeypatch.setattr(NW.NetworkTab, "_live_run", lambda self, live: made.append(live))
    with app.open(mfr="stern") as w:
        _on(w)
        yield w, _machine(w), made


def _end(w, net, one, why=""):
    with one["cond"]:
        one.update(done=True, why=why)
        one["cond"].notify_all()
    w.run(net._live_ended, one, why or "Live view stopped.", "ok", None)


def test_the_app_and_a_phone_share_one_view(live):
    w, net, made = live
    host = net.phone
    assert host.watch() == "" and len(made) == 1 and not net.get("screen_live") and net.live_frame(0, 0) is None
    assert w.call("network.start_live") and len(made) == 1 and net.get("screen_live")
    w.call("network.stop_live")                                 # the app's side ends, the phone goes on
    assert not net.get("screen_live") and made[0]["stop"] is False
    w.call("network.start_live")
    host.unwatch()
    w.drain()
    assert made[0]["stop"] is False and net.get("screen_live")  # and the other way round
    w.call("network.stop_live")
    assert made[0]["stop"] is True
    assert host.watch() == "" and len(made) == 2                # one that is ending is not joined


def test_leaving_the_screen_page_leaves_the_phones_view(live):
    w, _net, made = live
    host = _host(w)
    host.watch()
    w.call("network.open_sub", "screen")
    w.call("network.open_sub", "care")
    assert made[0]["stop"] is False
    host.unwatch()
    w.drain()
    assert made[0]["stop"] is True


def test_the_phones_pictures_and_how_they_end(live):
    w, net, made = live
    host = net.phone
    host.watch()
    one = made[0]
    assert host.frame(0, 0.01) == (0, None, None)               # none yet
    with one["cond"]:
        one.update(seq=3, jpeg=b"pic")
    assert host.frame(0, 0.01) == (3, b"pic", None) and host.frame(3, 0.01) == (3, None, None)
    _end(w, net, one, "The machine went away.")
    assert host.frame(3, 0.01) == (0, None, "The machine went away.")
    assert not net.get("screen_note")                           # the app's page was not watching


def test_a_run_or_another_machine_ends_the_phones_view(live):
    w, net, made = live
    host = net.phone
    host.watch()
    w.run(net.on_running, True, "write")
    assert made[0]["stop"] is True and host.frame(0, 0.01) == (0, None, PH.BUSY) and host.watch() == PH.BUSY
    w.run(net.on_running, False, "write")
    assert host.watch() == ""
    _machine(w, "root@192.168.1.51")
    assert made[1]["stop"] is True
    _machine(w, "")
    assert host.watch() == PH.NO_MACHINE


def test_turning_it_off_ends_the_view(live):
    w, net, made = live
    view = json.loads(_ask(net.phone.server, "POST", "/p/screen/open", {}, key=net.phone.key())[1])["view"]
    assert view and len(made) == 1
    w.call("network.phone_set", False)
    w.drain()
    assert made[0]["stop"] is True


# ---- the score feed pointed here
def test_send_scores_here(app, tmp_path):
    from tests.test_webui_modes import _card_project, _project
    proj = _card_project(tmp_path / "le", "godzilla_le-1_16_0.raw")
    with app.open(mfr="stern") as w:
        assert w.call("network.phone_scores") is False          # not on
        _project(w, proj)
        _on(w)
        here = _phone(w)["scores_to"]
        assert w.call("network.phone_scores") is True and not w.asked
        s = w.state("modes")
        assert s["feed_on"] and s["feed_live"] and s["feed_url"] == here
        other = "http://192.168.1.99:8080/scores"
        w.call("modes.set_score_feed", True, other)
        w.answers.append("no")
        assert w.call("network.phone_scores") is False and other in str(w.asked[-1])
        assert w.state("modes")["feed_url"] == other
        w.answers.append("yes")
        assert w.call("network.phone_scores") is True and w.state("modes")["feed_url"] == here
        asked = len(w.asked)
        w.call("modes.set_score_feed", True, "http://192.168.1.7:8765/scores")
        assert w.call("network.phone_scores") is True and len(w.asked) == asked     # this computer's own old address


# ------------------------------------------------------------------------------------------------ the firewall
@pytest.mark.parametrize("look,said", [
    ({"enabled": False, "block": True}, ("", False)),
    ({"enabled": True, "allow": True, "profiles": 2}, ("", False)),
    ({"enabled": True, "own": True, "profiles": 2}, ("", False)),
    ({"enabled": True, "profiles": 2}, (FW.CLOSED, True)),
    ({"enabled": True, "own": True, "block": True, "profiles": 2}, (FW.CLOSED, True)),
    ({"enabled": True, "profiles": 4}, (FW.PUBLIC, False)),
    ({"enabled": True, "profiles": 6}, (FW.CLOSED, True))])
def test_what_windows_firewall_means(look, said):
    assert FW.verdict(look) == said


def test_the_rule_is_for_the_page_and_the_home_network():
    text = FW.open_script(r"C:\Dave's PAD\app.exe", 8765)
    assert "localport=8765" in text and "remoteip=localsubnet" in text and "profile=private,domain" in text
    assert "'C:\\Dave''s PAD\\app.exe'" in text and "Remove(" not in text
    inner = re.search(r"'-EncodedCommand','([^']+)'", FW.open_command("x.exe", 8765)[-1]).group(1)
    assert base64.b64decode(inner).decode("utf-16-le") == FW.open_script("x.exe", 8765)


@pytest.mark.skipif(sys.platform != "win32" or not shutil.which("powershell.exe"), reason="Windows' own shell")
def test_windows_can_read_the_scripts():
    """Parsed, never run."""
    for text in (FW.look_script("C:\\it's.exe"), FW.open_script("C:\\it's.exe", 8765)):
        given = base64.b64encode(text.encode("utf-16-le")).decode()
        ps = ("$e=$null;[void][Management.Automation.Language.Parser]::ParseInput([Text.Encoding]::Unicode.GetString("
              "[Convert]::FromBase64String('%s')),[ref]$null,[ref]$e);$e.Count" % given)
        got = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", ps], capture_output=True,
                             timeout=120, stdin=subprocess.DEVNULL)
        assert got.stdout.strip() == b"0"


def test_windows_that_gives_no_answer_is_no_warning():
    def run(args, timeout):
        raise subprocess.TimeoutExpired(args, timeout)
    assert FW.check(run) == ("", False) and FW.let_in(8765, run) is False


def test_threads_of_a_busy_app_do_not_hold_the_page(app, monkeypatch):
    """The app's loop stuck in a question: the page still answers, only a press waits, and says so."""
    with app.open(mfr="stern") as w:
        _on(w)
        _machine(w)
        host, hold = _host(w), threading.Event()
        w.ctx.loop.post(hold.wait, 20)
        try:
            began = time.monotonic()
            assert _ask(host.server, "GET", "/p/state", key=host.key())[0] == 200
            assert time.monotonic() - began < 3
            assert host.press("plus") == (PH.SLOW, False) and host.watch() == PH.SLOW
        finally:
            hold.set()
        w.drain()
        # nothing given up on goes on after all: the next press is not held up, and no screen runs for nobody
        w.drain()
        assert not w.state("network").get("buttons_busy") and not getattr(w.window.service("network"), "_live", None)
