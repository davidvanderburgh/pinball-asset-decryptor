"""PAD-2580: chat's vote on the Godot games (Spooky's Looney Tunes, Barrels of Fun).  pad_chat.gd with pad_modes.gd's own
score feed, run in Godot itself (skipped where there is none) against a server that answers as the app does."""
import http.server
import json
import os
import re
import shutil
import subprocess
import threading

import pytest

from tests.test_pad2467_names_godot import _func, _godot, _section
from pinball_decryptor.core import phone_page, twitch_votes

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CHAT = os.path.join(ROOT, "tools", "spooky_emu", "modes", "godot", "pad_chat.gd")
SRC = open(CHAT, encoding="utf-8").read()
needs_godot = pytest.mark.skipif(not _godot(), reason="Godot is not installed here")


def test_it_asks_with_the_apps_header_and_offers_only_what_the_app_knows():
    feed = _section("# ------------------------------------------------------------------ the score feed",
                    "# ------------------------------------------------------------------ PAD-2467")
    assert '"%s: 1"' % phone_page.CHAT_HEADER in feed
    for act in re.findall(r'"((?:award|handicap) \w+)"', SRC):
        assert act in twitch_votes.EFFECTS and twitch_votes.DO.fullmatch(act), act
    assert twitch_votes.DO.fullmatch("mode 12")


def _mode(d, port):
    shot = next(n for n in port["switch_ids"] if "left" in n)
    (d / "one.mode").write_text("name = One\nstart = %s\nseconds = 20\n" % shot)


def test_it_goes_on_beside_the_score_feeds_settings(tmp_path):
    import importlib.util
    spec = importlib.util.spec_from_file_location("mkbof2580", os.path.join(ROOT, "tools", "bof_emu", "modes", "mkbofmodes.py"))
    mb = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mb)
    for port in (mb.load_port("labyrinth-2026.01.30"),
                 json.load(open(os.path.join(ROOT, "tools", "spooky_emu", "modes", "ports", "legends_of_tera-2025.10.08.json"),
                                encoding="utf-8"))):
        d = tmp_path / port["id"] if "id" in port else tmp_path / str(len(port))
        d.mkdir()
        _mode(d, port)
        assert "pad_chat.gd" not in {rel for rel, _s, _m in mb.ms().pad_files(str(d), port)}
        (d / "scorefeed.cfg").write_text("feed http://127.0.0.1:1/scores\nlive\n")
        assert os.path.isfile({rel: s for rel, s, _m in mb.ms().pad_files(str(d), port)}["pad_chat.gd"])


HARNESS = '''extends Node
class FakePlayer:
	var data := {"score": 5000000, "extra_balls_earned": 0, "extra_balls_pending": 0, "ball_scores": [0, 0, 0, 0]}
class FakeGame:
	var game_title := "Test"
	var players := []
	var current_player = null
	var current_player_index := 0
	var ball := 1
	var tilted := false
	var extra_ball_limit := 1
	signal update_scores(p)
class FakeEv:
	signal game_started
	signal ball_started
	signal ball_ending
	signal game_ended
class FakeTrough:
	var ball_save_active := false
	var ball_save_timer := 0
	func start_ball_save(t = 0, _now = true):
		ball_save_active = true
		ball_save_timer = maxi(ball_save_timer, t)
	func add_balls(_n): pass
class FakeLeds:
	var items := {1: {"commands": {}}, 2: {"commands": {}}, 7: {"commands": {}}}
	func disable(n, pri, all): items[n]["commands"].erase(pri) if not all else items[n]["commands"].clear()
	func dark() -> int: return items.values().filter(func(i): return i["commands"].has(1100)).size()
%(flippers)s
var _Game := FakeGame.new()
var _Ev := FakeEv.new()
var _Leds := FakeLeds.new()
var _Flippers = FakeFlippers.new()
var trough := FakeTrough.new()
var dir := "."
var here := "."
var fonts := {}
var pr_game = null
var pr_flip_off := false
var fl_off := false
var video = null
var lv_hc_on := false
var cp_game := false
var co_game := 0
var ac_player: AudioStreamPlayer = null
var balls := 1
var live := true
var all := [{"name": "Kaiju Rush", "inside": "", "running": false, "pending": "", "once": "ball", "ran_ball": false, "ran_game": false},
	{"name": "Part", "inside": "Kaiju Rush", "running": false, "pending": "", "once": "", "ran_ball": false, "ran_game": false}]
func plog(s: String) -> void: print("LOG ", s)
func mx_bus(b: String) -> String: return b
static func co_count_name_ok(n: String) -> bool: return n != ""
func _trough(): return trough
func _score() -> int: return _Game.current_player.data.score if _Game.current_player != null else 0
func playing() -> bool: return live and not _Game.tilted
func _balls_in_play() -> int: return balls
func _add_balls(n: int) -> String:
	balls += n
	return "added"
func _led_on(n, c, pri): _Leds.items[n]["commands"][pri] = c
func _blocked(m) -> String: return "already ran this ball (start_once)" if m["once"] == "ball" and m["ran_ball"] else ""
func _game_mode(_m) -> String: return ""
func _earned(m, w, _picked) -> void:
	print("STARTED ", m["name"], " ", w)
	m["running"] = true
	m["ran_ball"] = true
%(code)s
func _process(_d) -> void:
	if feed_http != null: _feed_tick()
func wait(s: float) -> void: await get_tree().create_timer(s).timeout
func _ready() -> void:
	get_window().size = Vector2i(1360, 768)
	_feed_join()
	_Game.players.append(FakePlayer.new())
	_Game.current_player = _Game.players[0]
	_Ev.game_started.emit()
	_Ev.ball_started.emit()
%(story)s
	get_tree().quit()
'''
LOONEY = '''class FakeFlippers:
	var flippers_enabled := true
	var crossed := false
	func enable(_a = true, _b = true, _c = true, _d = true, inverted = false): crossed = inverted'''
BOF = '''class FakeFlippers:
	var flippers_enabled := true
	func enable(_force: bool = false): pass'''


class App:
    """What the app says to /chat: one vote after another, each won by the next of *dos*; the next once it was done."""

    def __init__(self, dos):
        self.dos, self.at, self.asked, self.live, self.said = dos, 0, [], [], []
        app = self

        class H(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                out = app.chat(body) if self.path == "/chat" else app.scores(body, self.headers.get("X-PAD-Chat"))
                out = json.dumps(out).encode() if out else b""
                self.send_response(200 if out else 204)
                self.send_header("Content-Length", str(len(out)))
                self.end_headers()
                self.wfile.write(out)

            def log_message(self, *a):
                pass
        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def scores(self, body, header):
        self.live.append((body.get("event"), header, body["scores"]))
        return {"chat": 1} if header else None

    def chat(self, body):
        self.asked.append(body)
        if body.get("done") and body["done"]["id"] == self.at + 1:
            self.said.append((self.dos[self.at], body["done"]["ok"], body["done"]["why"]))
            self.at += 1
        if self.at >= len(self.dos):
            return {"id": self.at + 1, "state": "idle", "want": 1}
        return {"id": self.at + 1, "state": "won", "left": 0, "votes": 3, "win": 1, "want": 0,
                "opts": [["KAIJU RUSH", 2], ["LIGHTS OUT", 1]], "do": self.dos[self.at]}


def _run(tmp_path, app, story, flippers=LOONEY):
    code = _section("# ------------------------------------------------------------------ the score feed",
                    "# ------------------------------------------------------------------ PAD-2137")
    code += "".join(_func(f) for f in ("font", "colour", "_screen", "_style", "_fit", "_arg_count"))
    (tmp_path / "main.gd").write_text(HARNESS % {"code": code, "story": story, "flippers": flippers}, encoding="utf-8")
    # the runtime's own waits, shortened: 30 s to try and 15 s to last
    (tmp_path / "pad_chat.gd").write_text(SRC.replace("WAIT := 30000", "WAIT := 2500").replace("LAST := 15000", "LAST := 2500")
                                          .replace("POLL := 1000", "POLL := 200"), encoding="utf-8")
    (tmp_path / "main.tscn").write_text('[gd_scene load_steps=2 format=3]\n[ext_resource type="Script" '
                                        'path="res://main.gd" id="1"]\n[node name="m" type="Node"]\n'
                                        'script = ExtResource("1")\n')
    (tmp_path / "project.godot").write_text('config_version=5\n[application]\nconfig/name="t"\n'
                                            'run/main_scene="res://main.tscn"\n')
    (tmp_path / "scorefeed.cfg").write_text("feed http://127.0.0.1:%d/scores\nlive\n" % app.srv.server_port)
    shot = os.environ.get("PAD2580_SHOT", "")
    got = subprocess.run([_godot(), "--path", str(tmp_path), "--audio-driver", "Dummy"] + ([] if shot else ["--headless"]),
                         capture_output=True, text=True, encoding="utf-8", timeout=120, cwd=str(tmp_path))
    app.srv.shutdown()
    app.srv.server_close()
    out = got.stdout + got.stderr
    assert "SCRIPT ERROR" not in out and "Parse Error" not in out and "SCRIPT ERR" not in out, out
    return out


@needs_godot
def test_everything_that_can_win_is_done_once_and_given_back(tmp_path):
    app = App(["award points", "handicap points", "award save", "award ball", "award extra", "award extra", "handicap flippers",
               "handicap lights", "mode 0", "mode 1", "stock rule 4"])
    out = _run(tmp_path, app, '''
	var seen := {}
	var till := Time.get_ticks_msec() + 45000
	while Time.get_ticks_msec() < till and _Leds.dark() == 0:
		if _Flippers.crossed: seen["crossed"] = true
		await wait(0.02)
	print("DARK ", _Leds.dark(), " CROSSED ", seen.has("crossed"), " NOW ", _Flippers.crossed)
	_Leds.items[2]["commands"] = {}      # the game clears them at a ball's start
	_Leds.items[7]["commands"][5] = "the game's own"
	await wait(0.6)
	print("DARK ", _Leds.dark())
	_Ev.ball_ending.emit()
	print("BALL END DARK ", _Leds.dark(), " KEPT ", _Leds.items[7]["commands"])
	while Time.get_ticks_msec() < till and not all[0]["running"]: await wait(0.05)
	await wait(1.0)
	all[0]["running"] = false
	print("PANEL ", chat.layer.visible, " ", chat.alpha)
	await wait(8.0)
	print("SCORE ", _score(), " BALLS ", balls, " SAVE ", trough.ball_save_timer, " EXTRA ", _Game.current_player.data)
	_Ev.game_ended.emit()
	await wait(1.0)
''')
    assert app.said == [("award points", 1, ""), ("handicap points", 1, ""), ("award save", 1, ""), ("award ball", 1, ""),
                        ("award extra", 1, ""), ("award extra", 0, "the game refused the extra ball"),
                        ("handicap flippers", 1, ""), ("handicap lights", 1, ""), ("mode 0", 1, ""),
                        ("mode 1", 1, ""), ("stock rule 4", 0, "the machine did not know it")], out
    # each exactly once: 5000000 + 10% = 5500000, less 10% = 4950000
    assert "SCORE 4950000 BALLS 2 SAVE 15" in out and '"extra_balls_pending": 1' in out, out
    assert "DARK 3 CROSSED true" in out and out.count("DARK 3") == 2 and "BALL END DARK 0" in out and "KEPT { 5: " in out, out
    assert out.count("STARTED Kaiju Rush chat's vote") == 1 and "PANEL true 1" in out
    first = app.asked[0]["can"]
    assert ["mode 0", "Kaiju Rush"] in first and not any(c[0] == "mode 1" for c in first)      # a part of another mode
    assert {c[0] for c in first} >= {"handicap flippers", "award extra", "handicap lights"}
    assert sum(1 for a in app.asked if a.get("over")) == 1 and app.asked[-1]["over"] == 1
    assert all(h == "1" for e, h, _s in app.live if e)
    assert any(s == [4950000] for _e, _h, s in app.live)      # a score taken from is posted lower too


@needs_godot
def test_what_cannot_be_done_is_tried_and_then_told(tmp_path):
    app = App(["award save", "mode 0", "award points"])
    out = _run(tmp_path, app, '''
	_Game.tilted = true
	await wait(3.6)
	_Game.tilted = false
	all[0]["ran_ball"] = true
	await wait(3.4)
	live = false
	await wait(1.0)
	live = true
	await wait(2.0)
	print("CAN ", chat.can())
''', BOF)
    assert app.said == [("award save", 0, "the ball was tilted"), ("mode 0", 0, "it had already run this ball"),
                        ("award points", 1, "")], out
    assert "handicap flippers" not in out.split("CAN ")[1]      # no crossed order in Barrels of Fun's Flippers


@needs_godot
def test_the_app_gone_mid_vote_leaves_the_game_alone(tmp_path):
    app = App(["handicap lights"])
    real = app.chat
    stop = []

    def chat(body):
        if len(app.asked) >= 3:
            stop.append(1)
            raise ConnectionResetError      # the app is closed
        return real(body)
    app.chat = chat
    out = _run(tmp_path, app, '''
	await wait(6.0)
	print("AFTER ", chat.on, " ", chat.alpha, " ", _Leds.dark(), " ", chat.layer.visible)
''')
    assert "chat: the app is not there" in out and "AFTER false 0 0 false" in out.replace("0.0", "0"), out
    assert len(stop) == 5      # five in a row, then it stops asking


@needs_godot
def test_an_app_without_votes_is_never_asked(tmp_path):
    app = App([])
    app.scores = lambda body, header: None
    out = _run(tmp_path, app, "\n\tawait wait(2.0)\n")
    assert app.asked == [] and "votes on" not in out
