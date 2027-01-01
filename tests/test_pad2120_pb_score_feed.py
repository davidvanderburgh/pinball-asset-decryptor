"""PAD-2120: the score feed on Pinball Brothers games.

The app keeps it in the title's mode folder (plugins/pb/score_feed.py, on plugins/mode_feed.py like JJP's and
Spooky's), the Network tab shows it for a PB game's update, mkpbmodes.build_cfg puts scorefeed.cfg in the update's
pad/vm beside padmodes.cfg, and the mode runtime (tools/padvm/pb_feed.h in padvm_pbio.so) posts: run here around a
fake FreeWPC game (tests/pb_feed_harness.c) against a real HTTP listener. The whole game is proven on the emulator
(tools/pb_modes/proof_pb2120.sh)."""
import http.server
import json
import os
import shutil
import subprocess
import sys
import threading

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
HARNESS = os.path.join(ROOT, "tests", "pb_feed_harness.c")
PADVM = os.path.join(ROOT, "tools", "padvm")

from pinball_decryptor.plugins.pb import custom_modes as CM            # noqa: E402
from pinball_decryptor.plugins.pb import score_feed as PF              # noqa: E402
from pinball_decryptor.plugins.stern import score_feed as SF           # noqa: E402

needs_gcc = pytest.mark.skipif(not sys.platform.startswith("linux") or not shutil.which("gcc"),
                               reason="the harness builds with gcc on Linux")
LABELS = [os.path.splitext(f)[0] for f in os.listdir(os.path.join(ROOT, "tools", "pb_modes", "ports"))
          if f.endswith(".json")]


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.setenv("PAD_PB_MODES_DIR", str(tmp_path))
    return tmp_path


# ---- the app side ------------------------------------------------------------------------------------------------
def test_every_pb_title_has_it():
    assert len(LABELS) >= 8
    for label in LABELS:
        assert PF.title_refusal(label) == "", label
    assert PF.title_refusal("") == PF.NO_TITLE
    assert PF.title_refusal("nosuch-1.0") == PF.NO_PORT % CM.display_name("nosuch-1.0")


def test_cfg_round_trip_in_the_title_folder(root):
    label = "queen-2.1G"
    assert PF.load(label) == (False, "") and not PF.wanted(label)
    PF.save(label, True, "http://192.168.1.50:8080/scores")
    PF.save_live(label, True)
    assert os.path.dirname(PF.cfg_path(label)) == os.path.join(str(root), label)
    text = open(PF.cfg_path(label), encoding="utf-8").read()
    assert "feed http://192.168.1.50:8080/scores\n" in text and "\nlive\n" in text and "off" not in text
    assert "\nport queen 2.1G\n" in text
    assert PF.wanted(label) == "http://192.168.1.50:8080/scores"
    PF.save(label, False)                                       # unticked: the address and live tick are kept
    assert PF.load(label) == (False, "http://192.168.1.50:8080/scores") and PF.live_on(label)
    assert not PF.wanted(label)


def test_the_update_carries_the_cfg_and_the_feed_alone_builds(root, tmp_path):
    label = "queen-2.1G"
    d = CM.title_dir(label)
    for fn in os.listdir(d):
        if fn.endswith(".mode"):
            os.remove(os.path.join(d, fn))
    _modes, problems = CM.check(label)
    assert any("no .mode files" in p for p in problems)         # nothing to put on the machine
    PF.save(label, True, "http://192.168.1.50:8080/scores")
    out = str(tmp_path / "vm")
    p = CM.stage(label, out)
    assert os.path.basename(p) == "padmodes.cfg"
    assert open(os.path.join(out, "scorefeed.cfg"), encoding="utf-8").read() == open(PF.cfg_path(label),
                                                                                       encoding="utf-8").read()
    cfg = open(p, encoding="utf-8").read()
    assert "0 modes" in cfg and "addr in_game " in cfg and "addr scores " in cfg


def test_contract_is_sterns_shape():
    c = PF.contract("http://192.168.1.50:8080/scores")
    body = json.loads(c["request"].split("\n\n", 1)[1])
    assert list(body) == [n for n, _t, _w in PF.FIELDS] == list(PF.SAMPLE)
    stern = [n for n, _t, _w in SF.FIELDS]
    assert [n for n in stern if n in body] == list(body)        # Stern's fields, in Stern's order
    assert list(PF.LIVE_SAMPLE) + ["won", "points"] == [n for n, _t, _w in PF.LIVE_FIELDS]      # PAD-2750: a mode_result's
    assert [e["name"] for e in c["live"]["events"]] == list(PF.LIVE_EVENTS)


def test_network_tab_and_feed_for_a_pb_game():
    win = open(os.path.join(ROOT, "pinball_decryptor", "webui", "window.py"), encoding="utf-8").read()
    assert 'g("spooky_modes") or g("pb_modes") or g("bof_modes") or g("ap_modes") or g("dp_modes") or g("ped_feed") or _ssh_offered(mfr),' in win
    from pinball_decryptor.webui.tabs.modes import ModesTab

    class Stub:
        _jjp_on = _spk_feed_on = staticmethod(lambda: False)
        _pb_feed_on = staticmethod(lambda: True)
        _pb_card = staticmethod(lambda: "")
    mod, label = ModesTab._title_feed(Stub())
    assert mod is PF and label == ""


def test_runtime_carries_the_feed():
    h = open(os.path.join(PADVM, "pbmodes.h"), encoding="utf-8").read()
    assert '#include "pb_feed.h"' in h and "pb_feed_arm(d);" in h and "pb_feed_tick(g, t, bo, up, bu, pf);" in h
    assert "if (!PM.n && (role == 2 ? !pbs_wanted(d) && !pbn_wanted(d) : !pbf_wanted(d) && !pbl_wanted(d) && !pbs_wanted(d) && !own_wanted()" in h   # a folder of only the feed (or PAD-2134's sounds) still runs
    sys.path.insert(0, PADVM)
    import build as B
    names = [os.path.basename(p) for p in B.sources("pbio")]
    assert "pb_feed.h" in names and "jjp_feed.c" in names       # the .sha goes stale when either changes
    assert open(os.path.join(PADVM, "padvm_pbio.so.sha")).read().strip() == B.source_hash("pbio")


# ---- the machine side: pb_feed.h around a fake game --------------------------------------------------------------
class _Sink:
    """An HTTP server that records each POST body; *status* is what it answers."""

    def __init__(self, status=200):
        bodies, sink = [], self

        class H(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                n = int(self.headers.get("Content-Length") or 0)
                bodies.append(self.rfile.read(n).decode())
                self.send_response(sink.status)
                self.end_headers()

            def log_message(self, *_a):
                pass

        self.status, self.bodies = status, bodies
        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = "http://127.0.0.1:%d/scores" % self.srv.server_port

    def json(self):
        return [json.loads(b) for b in self.bodies]

    def close(self):
        self.srv.shutdown()


@pytest.fixture(scope="module")
def harness(tmp_path_factory):
    out = str(tmp_path_factory.mktemp("h") / "pb_feed_harness")
    subprocess.run(["gcc", "-O1", "-Wall", "-Wextra", "-Wno-unused-function", "-Wno-unused-parameter", "-o", out,
                    HARNESS, "-lpthread"], check=True)
    return out


def _run(harness, tmp_path, cfg, script, timeout=60):
    d = tmp_path / "vm"
    d.mkdir(exist_ok=True)
    (d / "scorefeed.cfg").write_text(cfg)
    (tmp_path / "s.txt").write_text(script)
    p = subprocess.run([harness, str(d), str(tmp_path / "s.txt")], capture_output=True, text=True, timeout=timeout)
    return p.returncode, p.stderr


#   tick in_game in_tilt in_bonus player_up ball_up valid_playfield
TWO_PLAYERS = """tick 0 0 0 0 0 0
tick 1 0 0 1 1 0
score 1 1000
tick 1 0 0 1 1 1
sleep 1100
score 1 25000
tick 1 0 0 1 1 1
tick 1 0 1 1 1 1
tick 1 0 0 2 1 0
score 2 31000
tick 1 0 0 2 1 1
tick 1 0 1 2 1 1
tick 1 0 0 1 2 0
score 1 40000
tick 1 0 0 1 2 1
tick 1 1 0 1 2 1
tick 1 1 0 2 2 0
tick 1 0 0 2 2 1
tick 1 0 1 2 2 1
tick 1 0 0 2 2 1
tick 0 0 0 2 2 1
"""


@needs_gcc
def test_a_two_player_game_posts_live_events_then_its_report(harness, tmp_path):
    s = _Sink()
    try:
        rc, log = _run(harness, tmp_path, "feed %s\ntitle Queen 2.1G\nport queen 2.1G\nlive\n" % s.url, TWO_PLAYERS)
        assert rc == 0, log
        got = s.json()
    finally:
        s.close()
    assert "score feed: armed" in log
    ev = [(m.get("event"), m.get("player"), m.get("ball")) for m in got if "event" in m]
    assert ev[0] == ("game_start", 1, 0)
    assert [e for e, _p, _b in ev] == ["game_start", "ball_start", "score", "ball_end", "player_change", "ball_start",
                                       "ball_end", "player_change", "ball_start", "ball_end", "player_change",
                                       "ball_start", "ball_end", "game_end"], ev
    assert ("ball_start", 2, 2) in ev
    rep = [m for m in got if "event" not in m]
    assert len(rep) == 1
    assert rep[0] == {"source": "PAD score feed", "game": "Queen 2.1G", "port": "queen 2.1G", "game_number": 1,
                      "game_type": "standard", "challenge": None, "time": rep[0]["time"], "players": 2,
                      "scores": [40000, 31000], "insider": None}
    assert got.index(rep[0]) == len(got) - 1                    # the live game_end goes out first, as on Stern


@needs_gcc
def test_report_only_and_a_game_stopped_mid_ball_is_not_reported(harness, tmp_path):
    s = _Sink()
    try:
        rc, log = _run(harness, tmp_path, "feed %s\n" % s.url,
                       "tick 1 0 0 1 1 0\nscore 1 5000\ntick 1 0 0 1 1 1\ntick 0 0 0 1 1 1\n"     # Start held: stopped
                       "tick 1 0 0 1 1 0\nscore 1 7000\ntick 1 0 0 1 1 1\ntick 1 0 1 1 1 1\n"
                       "tick 1 0 0 1 1 1\ntick 0 0 0 1 1 1\n")
        assert rc == 0, log
        got = s.json()
    finally:
        s.close()
    assert "game 1 stopped mid-ball" in log
    assert [m.get("event") for m in got] == [None]              # no live events without `live`
    assert got[0]["game_number"] == 2 and got[0]["players"] == 1 and got[0]["scores"] == [7000]


@needs_gcc
def test_the_ball_up_counted_past_the_last_ball_is_the_game_end(harness, tmp_path):
    # Queen 2.1G on the rig: after the last ball's bonus the game counts the ball up to 4, then in_game goes to 0
    s = _Sink()
    try:
        rc, log = _run(harness, tmp_path, "feed %s\n" % s.url,
                       "tick 1 0 0 1 3 0\nscore 1 9767120\ntick 1 0 0 1 3 1\ntick 1 0 1 1 3 1\n"   # ball 3's bonus
                       "tick 1 0 0 1 4 1\ntick 0 0 0 1 4 1\n")
        assert rc == 0, log
    finally:
        s.close()
    assert "stopped mid-ball" not in log, log
    got = s.json()
    assert len(got) == 1 and got[0]["scores"] == [9767120], got


@needs_gcc
def test_a_ball_start_holds_before_it_counts(harness, tmp_path):
    s = _Sink()
    try:
        rc, log = _run(harness, tmp_path, "feed %s\nlive\n" % s.url,
                       "tick 1 0 0 1 1 0\nsleep 700\ntick 1 0 0 1 1 0\n"     # no switch hit yet: the hold counts it
                       "tick 1 0 1 1 1 0\ntick 1 0 0 1 2 0\ntick 0 0 0 1 2 0\n")
        assert rc == 0, log
    finally:
        s.close()
    got = [b.get("event", "report") for b in s.json()]
    assert got == ["game_start", "ball_start", "ball_end", "game_end", "report"], got


@needs_gcc
def test_a_shoot_again_ball_ended_by_the_service_menu_is_not_reported(harness, tmp_path):
    s = _Sink()
    try:
        rc, log = _run(harness, tmp_path, "feed %s\n" % s.url,
                       "tick 1 0 0 1 1 0\ntick 1 0 0 1 1 1\ntick 1 0 1 1 1 1\n"     # ball 1's bonus
                       "tick 1 0 0 1 1 0\ntick 1 0 0 1 1 1\n"                      # shoot again: in play once more
                       "tick 0 0 0 1 1 1\n")
        assert rc == 0, log
    finally:
        s.close()
    assert "stopped mid-ball" in log and not s.bodies


@needs_gcc
def test_a_server_that_is_down_three_tries_then_dropped(harness, tmp_path):
    import socket
    k = socket.socket()
    k.bind(("127.0.0.1", 0))
    port = k.getsockname()[1]
    k.close()
    rc, log = _run(harness, tmp_path, "feed http://127.0.0.1:%d/s\n" % port,
                   "tick 1 0 0 1 1 1\ntick 1 1 0 1 1 1\ntick 0 0 0 1 1 1\nsleep 22000\n", timeout=90)
    assert rc == 0
    assert log.count("not taken on try") == 3 and "game 1 DROPPED after 3 tries" in log
    assert "refused the connection" in log


@needs_gcc
@pytest.mark.parametrize("cfg,why", [("feed http://192.168.1.50/s\noff\n", "off (scorefeed.cfg says so)"),
                                     ("title T\n", "names no address"),
                                     ("feed http://scores.local/s\n", "not an http:// address with an IPv4")])
def test_off_or_unusable_is_not_armed(harness, tmp_path, cfg, why):
    rc, log = _run(harness, tmp_path, cfg, "tick 1 0 0 1 1 1\ntick 0 0 0 1 1 1\n")
    assert rc == 0 and why in log and "armed" not in log
