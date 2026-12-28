"""PAD-2101: the score feed on Jersey Jack games (sandro on Pinside: "Will the Score Feed features be coming to other
platforms? ... I'm most interested in JJP machines!").

The app keeps it in the title's mode folder (plugins/jjp/score_feed.py), the folder carries it to the machine
(mkjjpmodes.folder_files), and the mode runtime posts it (tools/jjp_emu/jjp_feed.c, driven here by
tests/jjp_feed_harness.c around a fake game, against a real HTTP listener)."""
import http.server
import json
import os
import shutil
import socket
import subprocess
import sys
import threading

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools", "jjp_emu"))

from pinball_decryptor.plugins.jjp import custom_modes as CM          # noqa: E402
from pinball_decryptor.plugins.jjp import score_feed as JF            # noqa: E402
from pinball_decryptor.plugins.stern import score_feed as SF          # noqa: E402

HARNESS = os.path.join(ROOT, "tests", "jjp_feed_harness.c")
FEED_C = os.path.join(ROOT, "tools", "jjp_emu", "jjp_feed.c")
needs_gcc = pytest.mark.skipif(not sys.platform.startswith("linux") or not shutil.which("gcc"),
                               reason="the harness builds with gcc on Linux")


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.setattr(CM, "modes_root", lambda: str(tmp_path))
    return tmp_path


# ---- the app side ------------------------------------------------------------------------------------------------
def test_titles_whose_game_end_the_runtime_sees():
    for label in ("Godfather-v02.03", "Wonka-v03.03", "GunsNRoses-v03.03", "ToyStory-v02.04", "WizardOfOz-v08.02"):
        assert JF.title_refusal(label) == "", label
    for label in ("HarryPotter-v01.26", "Sonic-v00.926", "Avatar-v01.03"):   # no (or unfound) game start hooks
        assert "cannot see when its games end" in JF.title_refusal(label)
    assert JF.title_refusal("") == JF.NO_TITLE


def test_cfg_round_trip_keeps_address_and_live_when_off(root):
    label = "Godfather-v02.03"
    assert JF.load(label) == (False, "") and not JF.wanted(label)
    JF.save(label, True, "http://192.168.1.50:8080/scores")
    JF.save_live(label, True)
    text = open(JF.cfg_path(label), encoding="utf-8").read()
    assert "feed http://192.168.1.50:8080/scores\n" in text and "\nlive\n" in text and "\noff\n" not in text
    assert "title The Godfather 02.03\n" in text and "port Godfather 02.03\n" in text
    assert JF.wanted(label) == "http://192.168.1.50:8080/scores"
    JF.save(label, False)                                   # off: the address and the live tick stay
    assert JF.load(label) == (False, "http://192.168.1.50:8080/scores") and JF.live_on(label)
    assert open(JF.cfg_path(label), encoding="utf-8").read().endswith("off\n") and not JF.wanted(label)
    JF.save(label, True)                                    # on again, nothing retyped
    assert JF.wanted(label) == "http://192.168.1.50:8080/scores"
    JF.save(label, True, "https://example.com/x")           # not one the machine can post to
    assert JF.load(label)[0] and not JF.wanted(label)


def test_the_folder_carries_the_cfg(root):
    import mkjjpmodes
    label = "Godfather-v02.03"
    JF.save(label, True, "http://10.0.0.2/s")
    names = [fn for fn, _p in mkjjpmodes.folder_files(str(root / label))]
    assert JF.CFG_NAME in names and mkjjpmodes.FEED_CFG == JF.CFG_NAME
    src = open(os.path.join(ROOT, "tools", "jjp_emu", "mkjjpmodes.py"), encoding="utf-8").read()
    assert 'if not modes and not os.path.isfile(os.path.join(a.modes, FEED_CFG)) \\' in src   # stick: feed alone ok
    assert 'and not os.path.isfile(os.path.join(a.modes, CLIPS_CFG)) \\' in src             # PAD-2135: clips alone ok
    assert 'and not os.path.isfile(os.path.join(a.modes, LIGHTS_FILE)) \\' in src           # PAD-2139: light shows alone ok
    assert 'and not os.path.isfile(os.path.join(a.modes, SEED_FILE))' in src                # PAD-2140: settings alone ok


def test_contract_is_sterns_shape_without_insider_logins_or_modes():
    c = JF.contract("http://10.0.0.5:9000/x")
    head, body = c["request"].split("\n\n", 1)
    assert head.startswith("POST /x HTTP/1.0\nHost: 10.0.0.5:9000\n") and "Content-Length: %d" % len(body) in head
    sample = json.loads(body)
    assert list(sample) == [n for n, _t, _w in JF.FIELDS] == [n for n, _t, _w in SF.FIELDS][:10] + ["names"]
    assert sample["insider"] is None
    assert [e["name"] for e in c["live"]["events"]] == list(JF.LIVE_EVENTS)
    assert all(n not in ("mode", "kind") for n in (f["name"] for f in c["live"]["fields"]))
    for text in (JF.TIP, JF.LIVE_TIP, JF.NOTE, JF.OVERLAY_TIP, c["answer"], c["live"]["answer"]):
        assert "Insider" not in text and "Stern" not in text and "Write puts" not in text


def test_network_tab_shows_it_for_jjp_without_a_project():
    js = open(os.path.join(ROOT, "pinball_decryptor", "webui", "static", "js", "tabs", "network.js"),
              encoding="utf-8").read()
    assert "const feed = !!s.feed_shown && !!(n.project || s.feed_modes);" in js
    # PAD-2137: online co-op on a title only when its maker keeps it (JJP, Spooky, PB), not BoF or P-ROC
    assert "${!s.feed_modes || (n.online && n.online.title) ? html`<${OnlineCoop}" in js


def test_runtime_hash_covers_the_feed_source():
    src = open(os.path.join(ROOT, "pinball_decryptor", "plugins", "jjp", "custom_modes.py"), encoding="utf-8").read()
    assert '"jjp_feed.c"' in src
    jm = open(os.path.join(ROOT, "tools", "jjp_emu", "jjpmodes.c"), encoding="utf-8").read()
    assert '#include "jjp_feed.c"' in jm and "feed_install(moddir);" in jm
    assert jm.index("feed_install(moddir);") < jm.index("if (!npm && !nst && !lsh && !pr_on && !ac_wanted()) { watch_only(); return NULL; }")  # PAD-2132: practice keeps the thread


# ---- the machine side: jjp_feed.c around a fake game -------------------------------------------------------------
class _Sink:
    """An HTTP server that records each POST body; *status* is what it answers."""

    def __init__(self, status=200):
        bodies, sink = [], self

        class H(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                n = int(self.headers.get("Content-Length") or 0)
                bodies.append((self.path, self.headers.get("User-Agent"), self.rfile.read(n).decode()))
                self.send_response(sink.status)
                self.end_headers()

            def log_message(self, *_a):
                pass

        self.status, self.bodies = status, bodies
        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = "http://127.0.0.1:%d/scores" % self.srv.server_port

    def json(self):
        return [json.loads(b) for _p, _ua, b in self.bodies]

    def close(self):
        self.srv.shutdown()


@pytest.fixture(scope="module")
def harness(tmp_path_factory):
    out = str(tmp_path_factory.mktemp("h") / "jjp_feed_harness")
    subprocess.run(["gcc", "-O1", "-Wall", "-Wextra", "-Wno-unused-function", "-o", out, HARNESS, "-lpthread"],
                   check=True)
    return out


def _run(harness, tmp_path, cfg, script, timeout=60):
    d = tmp_path / "modes"
    d.mkdir(exist_ok=True)
    (d / "scorefeed.cfg").write_text(cfg)
    (tmp_path / "s.txt").write_text(script)
    p = subprocess.run([harness, str(d), str(tmp_path / "s.txt")], capture_output=True, text=True, timeout=timeout)
    return p.returncode, p.stderr


GAME = """start
ball 1
score 1 1000
players 2
ball 2
score 2 2500
score 1 4000
ball 1
attract
"""


@needs_gcc
def test_a_game_posts_its_report(harness, tmp_path):
    s = _Sink()
    try:
        rc, log = _run(harness, tmp_path, "feed %s\ntitle The Godfather 02.03\nport Godfather 02.03\n" % s.url, GAME)
    finally:
        s.close()
    assert rc == 0, log
    assert "score feed: armed" in log and "game 1 posted to %s (HTTP 200)" % s.url in log
    [rep] = s.json()
    assert list(rep) == ["source", "game", "port", "game_number", "game_type", "challenge", "time", "players",
                         "scores", "insider"]
    assert rep == dict(rep, source="PAD score feed", game="The Godfather 02.03", port="Godfather 02.03",
                       game_number=1, game_type="standard", challenge=None, players=2, scores=[4000, 2500],
                       insider=None)
    assert s.bodies[0][0] == "/scores" and s.bodies[0][1] == "PAD-score-feed"


@needs_gcc
def test_live_events_then_the_report(harness, tmp_path):
    s = _Sink()
    try:
        rc, log = _run(harness, tmp_path, "feed %s\ntitle T\nport t 1\nlive\n" % s.url,
                       "type challenge The Don's Test\nstart\nball 1\nscore 1 500\nscorehook\nplayers 2\nballend\n"
                       "ball 2\nsleep 1100\nscore 2 700\nscorehook\nballend\nattract\n")
    finally:
        s.close()
    assert rc == 0, log
    got = s.json()
    assert [g.get("event") for g in got] == ["game_start", "ball_start", "score", "ball_end", "player_change",
                                             "ball_start", "score", "ball_end", "game_end", None]
    assert [g["seq"] for g in got[:-1]] == list(range(got[0]["seq"], got[0]["seq"] + 9))
    assert got[5]["player"] == 2 and got[5]["ball"] == 1 and got[5]["players"] == 2
    assert got[-2]["scores"] == [500, 700] and got[-1]["scores"] == [500, 700]
    assert got[-1]["game_type"] == "challenge" and got[-1]["challenge"] == "The Don's Test"


@needs_gcc
def test_the_last_of_two_quick_scores_goes_out_without_a_third(harness, tmp_path):
    """PAD-2608: the game calls the score hook only as a score is made, so one held back must be sent on its own."""
    s = _Sink()
    try:
        rc, log = _run(harness, tmp_path, "feed %s\ntitle T\nport t 1\nlive\n" % s.url,
                       "start\nball 1\nscore 1 500\nscorehook\nscore 1 800\nscorehook\nsleep 900\nattract\n")
    finally:
        s.close()
    assert rc == 0, log
    assert [g["scores"] for g in s.json() if g.get("event") == "score"] == [[500], [800]]


@needs_gcc
def test_scores_zeroed_at_attract_still_reported(harness, tmp_path):
    s = _Sink()
    try:
        rc, log = _run(harness, tmp_path, "feed %s\n" % s.url, "start\nball 1\nscore 1 9000\nscorehook\nzero\nattract\n")
    finally:
        s.close()
    assert rc == 0, log
    assert s.json()[0]["scores"] == [9000]


@needs_gcc
def test_service_menu_and_a_restart_are_not_reported(harness, tmp_path):
    s = _Sink()
    try:
        rc, log = _run(harness, tmp_path, "feed %s\n" % s.url,
                       "start\nball 1\nscore 1 10\ndiag\nattract\nstart\nball 1\nscore 1 20\nstart\nball 1\n"
                       "score 1 30\nattract\n")
    finally:
        s.close()
    assert rc == 0, log
    assert "game 1 left for the service menu - not reported" in log
    assert "game 2 started over before its end" in log
    assert [(g["game_number"], g["scores"]) for g in s.json()] == [(3, [30])]


@needs_gcc
def test_start_pressed_on_the_end_screens_still_reports_the_finished_game(harness, tmp_path):
    """PAD-2412: Start straight after the last ball goes to the next game with no attract between."""
    s = _Sink()
    try:
        rc, log = _run(harness, tmp_path, "feed %s\n" % s.url,
                       "start\nplayers 2\nleft 0\nball 1\nscore 1 500\nballend\nball 2\nscore 2 700\nballend\n"
                       "start\nball 1\nscore 1 20\nattract\n")
    finally:
        s.close()
    assert rc == 0, log
    assert [(g["game_number"], g["players"], g["scores"]) for g in s.json()] == [(1, 2, [500, 700]), (2, 1, [20])]


@needs_gcc
@pytest.mark.parametrize("steps", [
    "left 0\nball 1\nscore 1 500\nballend\n",                       # player 2 has not played the last ball
    "left 1\nball 1\nballend\nball 2\nscore 2 700\nballend\n",      # a ball each still to play
    "left 0\nball 1\nballend\nball 2\nballend\nball 2\nscore 2 9\n",  # an extra ball is being played
])
def test_a_reset_before_the_last_ball_is_over_is_not_reported(harness, tmp_path, steps):
    s = _Sink()
    try:
        rc, log = _run(harness, tmp_path, "feed %s\n" % s.url,
                       "start\nplayers 2\n" + steps + "start\nball 1\nscore 1 20\nattract\n")
    finally:
        s.close()
    assert rc == 0, log
    assert "game 1 started over before its end" in log
    assert [(g["game_number"], g["scores"]) for g in s.json()] == [(2, [20])]


@needs_gcc
def test_no_attract_list_the_state_ends_the_game(harness, tmp_path):
    s = _Sink()
    try:
        rc, log = _run(harness, tmp_path, "feed %s\n" % s.url,
                       "noattract\nstart\nball 1\nscore 1 777\nsleep 600\ninplay 0\nstate 2\nsleep 1500\n")
    finally:
        s.close()
    assert rc == 0, log
    assert [g["scores"] for g in s.json()] == [[777]]


@needs_gcc
def test_a_server_that_is_down_three_tries_then_dropped(harness, tmp_path):
    k = socket.socket()
    k.bind(("127.0.0.1", 0))
    port = k.getsockname()[1]
    k.close()                                               # nothing listens: refused
    rc, log = _run(harness, tmp_path, "feed http://127.0.0.1:%d/s\n" % port, "start\nball 1\nattract\n"
                   "sleep 23000\n", timeout=90)
    assert rc == 0, log
    assert "game 1 not taken on try 1 of 3" in log and "game 1 not taken on try 3 of 3" in log
    assert "game 1 DROPPED after 3 tries" in log


@needs_gcc
@pytest.mark.parametrize("cfg, why", [("off\nfeed http://10.0.0.1/s\n", "off (scorefeed.cfg says so)"),
                                      ("title x\n", "names no address"),
                                      ("feed https://10.0.0.1/s\n", "not an http:// address with an IPv4 server"),
                                      ("feed http://scores.local/s\n", "not an http:// address with an IPv4 server")])
def test_off_or_unusable_is_not_armed(harness, tmp_path, cfg, why):
    rc, log = _run(harness, tmp_path, cfg, "start\n")
    assert rc == 3 and why in log


def test_the_network_tab_on_a_jjp_card(root, monkeypatch):
    from pinball_decryptor.webui.tabs import modes as M
    svc = M.ModesTab.__new__(M.ModesTab)
    state, said, card = {}, [], {"path": "D:/images/Godfather-v02.03.iso"}
    monkeypatch.setattr(svc, "set", lambda **kw: state.update(kw), raising=False)
    monkeypatch.setattr(svc, "project", lambda: "", raising=False)            # JJP: no project needed
    monkeypatch.setattr(svc, "_say", lambda text: said.append(text), raising=False)
    monkeypatch.setattr(svc, "_jjp_on", lambda: True, raising=False)
    monkeypatch.setattr(svc, "_jjp_card", lambda: card["path"], raising=False)
    monkeypatch.setattr(CM, "label_for_card", lambda path: os.path.splitext(os.path.basename(path))[0] if path else "")
    svc._publish_feed("")
    assert state["feed_shown"] is True and state["feed_modes"] is True and state["feed_on"] is False
    assert state["feed_tip"] == JF.TIP
    assert svc.set_score_feed(True, "http://192.168.1.50:8080/scores") is True
    assert JF.load("Godfather-v02.03") == (True, "http://192.168.1.50:8080/scores")
    assert state["feed_on"] is True and state["feed_note"] == JF.NOTE and state["feed_note_kind"] == ""
    assert svc.set_score_feed_live(True) is True and JF.live_on("Godfather-v02.03") and state["feed_live_note"]
    assert svc.set_score_feed(True, "http://pinball.local/") is True and state["feed_note_kind"] == "err"
    card["path"] = "D:/images/HarryPotter-v01.26.iso"                       # a game whose end it cannot see
    svc._publish_feed("")
    assert state["feed_shown"] is False
    assert svc.set_score_feed(True, "http://10.0.0.1/") is False and JF.load("HarryPotter-v01.26") == (False, "")
