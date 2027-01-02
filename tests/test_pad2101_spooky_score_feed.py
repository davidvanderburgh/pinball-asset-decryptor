"""PAD-2101: the score feed on Spooky games (sandro on Pinside: "Will the Score Feed features be coming to other
platforms? There seems to be some GitHub code for Spooky games...").

The app keeps it in the title's mode folder (plugins/spooky/score_feed.py, shared with JJP's by plugins/mode_feed.py),
the update builder ships it in pad/modes/ (mkspkmodes.pad_files), and each engine's mode runtime posts it: P-ROC
(padmodes_proc.py, run here against a real HTTP listener), Godot (pad_modes.gd) and Unity (PadModes.cs), whose
messages are checked here field for field against what the Network tab promises."""
import http.server
import importlib.util
import json
import os
import re
import socket
import sys
import threading
import time

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
MODES = os.path.join(ROOT, "tools", "spooky_emu", "modes")

from pinball_decryptor.plugins.spooky import custom_modes as CM       # noqa: E402
from pinball_decryptor.plugins.spooky import score_feed as KF         # noqa: E402
from pinball_decryptor.plugins.stern import score_feed as SF          # noqa: E402


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.setenv("PAD_SPOOKY_MODES_DIR", str(tmp_path))
    return tmp_path


# ---- the app side ------------------------------------------------------------------------------------------------
def test_unity_godot_and_proc_titles_have_it_pinheck_ones_do_not():
    for label in ("beetlejuice-2026.09.15.11", "scooby_doo-2025.12.01.09", "evil_dead-2026.07.15",
                  "legends_of_tera-2025.10.08", "rick_and_morty-2022.09.02", "alice_cooper-1.1.0.5"):
        assert KF.title_refusal(label) == "", label
    for label in ("jetsons-V004", "dominos-V006", "rob_zombie-V026"):
        why = KF.title_refusal(label)
        assert why == KF.NO_NET % CM.display_name(label) and "no network connection" in why
    assert KF.title_refusal("") == KF.NO_TITLE
    assert KF.title_refusal("nosuch-1.0") == KF.NO_PORT % CM.display_name("nosuch-1.0")


def test_cfg_round_trip_in_the_title_folder(root):
    label = "beetlejuice-2026.09.15.11"
    assert KF.load(label) == (False, "") and not KF.wanted(label)
    KF.save(label, True, "http://192.168.1.50:8080/scores")
    KF.save_live(label, True)
    text = open(KF.cfg_path(label), encoding="utf-8").read()
    assert os.path.dirname(KF.cfg_path(label)) == os.path.join(str(root), label)
    assert "feed http://192.168.1.50:8080/scores\n" in text and "title Beetlejuice 2026.09.15.11\n" in text
    assert "port beetlejuice 2026.09.15.11\n" in text and "live\n" in text and "off" not in text
    KF.save(label, False)                                      # unticked: address and live kept
    assert KF.load(label) == (False, "http://192.168.1.50:8080/scores") and KF.live_on(label)
    assert not KF.wanted(label) and "off\n" in open(KF.cfg_path(label), encoding="utf-8").read()


def test_the_update_carries_the_cfg(root):
    mk = CM.mk()
    label = "legends_of_tera-2025.10.08"
    port = CM.load_port(label)
    d = CM.title_dir(label)
    for fn in os.listdir(d):
        if fn.endswith(".mode"):
            os.remove(os.path.join(d, fn))
    with pytest.raises(mk.Refused, match="no .mode files"):    # nothing to put on the machine
        mk.pad_files(d, port)
    KF.save(label, True, "http://192.168.1.50:8080/scores")
    files = {p: src for p, src, _m in mk.pad_files(d, port)}
    assert files["modes/scorefeed.cfg"] == os.path.join(d, "scorefeed.cfg")
    assert "pad_modes.gd" in files                             # the runtime goes even with no modes


def test_contract_is_sterns_shape():
    c = KF.contract("http://192.168.1.50:8080/scores")
    assert c["request"].startswith("POST /scores HTTP/1.0") and '"insider":null' in c["request"]
    assert [f["name"] for f in c["fields"]] == [f[0] for f in KF.FIELDS]
    assert [f[0] for f in KF.FIELDS] == [f[0] for f in SF.FIELDS if f[0] != "minutes"][:10] + ["names"]          # Stern's, less what Spooky lacks
    assert {e["name"] for e in c["live"]["events"]} == set(KF.LIVE_EVENTS)
    for text in (KF.TIP, KF.LIVE_TIP, KF.NOTE, c["answer"], c["live"]["answer"]):
        assert "Stern" not in text and "Insider" not in text


def _nameless(fields):
    return [f[0] for f in fields if f[0] not in ("names", "mode", "kind")]    # PAD-2467, PAD-2633: not in every post


def _keys(src):
    return re.findall(r'\\?"(\w+)\\?":', src[src.index("source") - 2:])


def test_godot_and_unity_post_the_contract_fields_in_order():
    report, live = _nameless(KF.FIELDS), _nameless(KF.LIVE_FIELDS)[:-2]     # the names are added by nm_json, when typed
    gd = open(os.path.join(MODES, "godot", "pad_modes.gd"), encoding="utf-8").read()
    cs = open(os.path.join(MODES, "unity", "PadModes.cs"), encoding="utf-8").read()
    gd_report = gd.split("func _feed_report_json()")[1].split("\nfunc ")[0]
    gd_live = gd.split("func _feed_live(")[1].split("\nfunc ")[0]
    cs_report = cs.split("public string ReportJson()")[1].split("\n    }")[0]
    cs_live = cs.split("void Live(string ev, string mode = null, ")[1].split("\n    }")[0]
    assert _keys(gd_report) == report and _keys(cs_report) == report
    assert _keys(gd_live) == _keys(cs_live) == live + ["mode", "kind"]   # PAD-2633: the last two, on a mode's events
    for src in (gd.split("func _feed_result(")[1].split("\nfunc ")[0], cs.split("public void Result(CMode m, bool won) {")[1].split("\n    }")[0]):
        assert re.findall(r'\\?"(\w+)\\?":', src) == ["won", "points"]              # PAD-2750: a mode_result's
    # hooked where the game says so, whether or not there are modes
    ready = gd.split("func _ready()")[1].split("\nfunc ")[0]
    assert ready.index("_feed_join()") < ready.index("_trace_join()")
    assert "Feed.Make(Dir);" in cs.split("public void Load()")[1][:600]
    assert "Feed.On.GameEnd()" in cs.split("public void OnGameEnd()")[1][:400]
    assert "Feed.On.GameStart()" in cs.split("public void OnNewGame()")[1][:300]


# ---- the machine side: padmodes_proc.py's feed around a stand-in P-ROC game ----------------------------------------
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


class _P:
    def __init__(self):
        self.score = 0


class _Mode(object):
    Game = 2

    def __init__(self, game, priority, mode_type=3):
        self.game, self.priority = game, priority

    def add_switch_handler(self, *a):
        pass

    def mode_tick(self):
        return None


class _Game:
    def __init__(self):
        self.switches, self.modes, self.players = [], [], []
        self.ball, self.balls_per_game, self.current_player_index = 0, 3, 0
        self.game_tilted = False

    def current_player(self):
        return self.players[self.current_player_index] if self.players else None


def _wait(pred, secs=10):
    end = time.time() + secs
    while time.time() < end:
        if pred():
            return True
        time.sleep(0.05)
    return False


@pytest.fixture
def proc(tmp_path, monkeypatch):
    monkeypatch.setenv("PAD_MODES_LOG", str(tmp_path / "padmodes.log"))
    pm = _load("pad_padmodes_proc_t2101", os.path.join(MODES, "proc", "padmodes_proc.py"))
    pm.log_file = tmp_path / "padmodes.log"
    return pm


def _cfg(tmp_path, text):
    d = tmp_path / "modes"
    d.mkdir(exist_ok=True)
    (d / "scorefeed.cfg").write_text(text)
    return str(d)


def _log(tmp_path):
    p = tmp_path / "padmodes.log"
    return p.read_text() if p.exists() else ""


def test_a_two_player_game_posts_live_events_then_its_report(proc, tmp_path):
    sink = _Sink()
    try:
        d = _cfg(tmp_path, "feed %s\ntitle Rick and Morty 2022.09.02\nport rick_and_morty 2022.09.02\nlive\n"
                 % sink.url)
        fd = proc.make_feed(d)
        assert fd is not None and "score feed: armed - each game's scores to %s (and the live events)" % sink.url \
            in _log(tmp_path)
        g = _Game()
        rt = proc._runtime_class(_Mode)(g, [], {})
        g.players = [_P()]
        rt.evt_game_starting()
        g.ball = 1
        rt.evt_ball_starting()
        g.players.append(_P())                         # player 2 pressed Start during ball 1
        g.players[0].score = 120000
        rt.mode_tick()                                 # a score event
        g.players[0].score = 150000
        rt.mode_tick()                                 # within the second: no event
        rt.evt_ball_ending()
        g.current_player_index = 1
        rt.evt_ball_starting()
        g.players[1].score = 80000
        time.sleep(1.05)
        rt.mode_tick()
        rt.evt_ball_ending()
        rt.evt_tilt_ball_ending()                      # the same ball's end again: not sent twice
        g.players = []                                 # the game empties its players as it ends
        rt.evt_game_ending()
        assert _wait(lambda: any("event" not in b for b in sink.json()))
        got = sink.json()
        events = [b["event"] for b in got if "event" in b]
        assert events == ["game_start", "ball_start", "score", "ball_end", "player_change", "ball_start", "score",
                          "ball_end", "game_end"]
        report = [b for b in got if "event" not in b][0]
        assert list(report) == _nameless(KF.FIELDS)
        assert report["scores"] == [150000, 80000] and report["players"] == 2 and report["game_number"] == 1
        assert report["game"] == "Rick and Morty 2022.09.02" and report["port"] == "rick_and_morty 2022.09.02"
        assert report["game_type"] == "standard" and report["insider"] is None and report["challenge"] is None
        live = [b for b in got if b.get("event") == "game_end"][0]
        assert list(live) == _nameless(KF.LIVE_FIELDS)[:-2] and live["scores"] == [150000, 80000]
        assert [b["seq"] for b in got if "event" in b] == list(range(1, 10))
        assert all(p == "/scores" and ua == "PAD-score-feed" for p, ua, _b in sink.bodies)
        assert "score feed: game 1 posted to %s (HTTP 200)" % sink.url in _log(tmp_path)
    finally:
        sink.close()


def test_report_only_without_live_and_a_restart_is_not_reported(proc, tmp_path):
    sink = _Sink()
    try:
        proc.make_feed(_cfg(tmp_path, "feed %s\ntitle Alice Cooper\n" % sink.url))
        g = _Game()
        rt = proc._runtime_class(_Mode)(g, [], {})
        g.players = [_P()]
        rt.evt_game_starting()
        rt.evt_ball_starting()
        g.players[0].score = 5000
        rt.evt_game_starting()                         # started over mid-game
        rt.evt_ball_starting()
        g.players = [_P()]
        g.players[0].score = 7000
        rt.evt_ball_ending()
        rt.evt_game_ending()
        assert _wait(lambda: sink.bodies)
        time.sleep(0.3)
        got = sink.json()
        assert len(got) == 1 and got[0]["game_number"] == 2 and got[0]["scores"] == [7000]
        assert "score feed: game 1 started over before its end - not reported" in _log(tmp_path)
    finally:
        sink.close()


def test_a_server_that_is_down_three_tries_then_dropped(proc, tmp_path, monkeypatch):
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()                                          # nothing listens there
    monkeypatch.setattr(proc.Feed, "GAP", 0.1)
    proc.make_feed(_cfg(tmp_path, "feed http://127.0.0.1:%d/scores\n" % port))
    g = _Game()
    rt = proc._runtime_class(_Mode)(g, [], {})
    g.players = [_P()]
    rt.evt_game_starting()
    rt.evt_ball_starting()
    rt.evt_game_ending()
    assert _wait(lambda: "DROPPED" in _log(tmp_path))
    log = _log(tmp_path)
    assert "game 1 not taken on try 1 of 3" in log and "game 1 not taken on try 3 of 3" in log
    assert "score feed: game 1 DROPPED after 3 tries" in log


@pytest.mark.parametrize("cfg,why", [
    ("feed http://192.168.1.50/scores\noff\n", "score feed: off (scorefeed.cfg says so)"),
    ("title X\n", "names no address"),
    ("feed https://192.168.1.50/scores\n", "is not an http:// address with an IPv4 server"),
    ("feed http://scores.local/x\n", "is not an http:// address with an IPv4 server"),
    ("feed http://192.168.1.300/x\n", "is not an http:// address with an IPv4 server"),
])
def test_off_or_unusable_is_not_armed(proc, tmp_path, cfg, why):
    assert proc.make_feed(_cfg(tmp_path, cfg)) is None
    assert why in _log(tmp_path) and "armed" not in _log(tmp_path)


def test_the_proc_runtime_joins_for_the_feed_alone(proc, tmp_path):
    d = _cfg(tmp_path, "feed http://127.0.0.1:9/scores\n")
    (tmp_path / "modes" / "no_input_trace").write_text("")
    src = open(os.path.join(MODES, "proc", "padmodes_proc.py"), encoding="utf-8").read()
    join = src.split("\ndef join(")[1].split("\ndef ")[0]
    assert "fd = make_feed(" in join and "tr is None and fd is None" in join
    assert proc.make_feed(d) is not None


def test_network_tab_is_shown_for_spooky_and_jjp():
    src = open(os.path.join(ROOT, "pinball_decryptor", "webui", "window.py"), encoding="utf-8").read()
    assert '"Network": g("modes") or g("spike1_modes") or g("sam_feed") or g("whitestar_feed") or g("jjp_modes") or g("spooky_modes") or g("pb_modes") or g("bof_modes") or g("ap_modes") or g("dp_modes") or g("ped_feed") or _ssh_offered(mfr),' in src
