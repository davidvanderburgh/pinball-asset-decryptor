"""PAD-2466: the high score players' photos on the Godot games (Spooky's Looney Tunes, Barrels of Fun).  pad_modes.gd's
own photo and score feed sections, run in Godot itself (skipped where there is none) against a small server that
answers as the app does."""
import http.server
import io
import json
import os
import re
import shutil
import subprocess
import threading
import urllib.parse

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GD = os.path.join(ROOT, "tools", "spooky_emu", "modes", "godot", "pad_modes.gd")
SRC = open(GD, encoding="utf-8").read()
LINE = "# ------------------------------------------------------------------ "


def _section(start, end):
    a = SRC.index(start)
    return SRC[a:SRC.index(end, a)]


def _func(name):
    return re.search(r"(?ms)^(static )?func %s\(.*?(?=^\S)" % re.escape(name), SRC).group(0)


PHOTOS = _section(LINE + "PAD-2466", "# ---------------------------------------------------------------------------------------------- random clips")


def test_it_runs_with_no_modes_and_from_the_frame():
    ready = _func("_ready")
    assert re.search(r"(?m)^\tph_join\(\)", ready) and ready.index("_feed_join()") < ready.index("ph_join()")
    assert "if ph_http != null:\n\t\tph_tick()" in _func("_process")
    assert "ph_http.use_threads = true" in PHOTOS and "WorkerThreadPool.add_task(_ph_unpack" in PHOTOS


def test_the_times_are_the_spike_runtime_s():
    c = open(os.path.join(ROOT, "tools", "spike2_emu", "modes", "sdk", "pad_mode_runtime.c"), encoding="utf-8").read()
    for name in ("PH_LIST_MS", "PH_SHOW_MS", "PH_EVERY_MS", "PH_QUIET_MS", "PH_FADE_MS", "PH_HOLD_MS", "PH_IDS"):
        there = re.search(r"%s\s*=?\s*(\d+)" % name, c).group(1)
        assert re.search(r"const %s := (\d+)" % name, PHOTOS).group(1) == there, name


HARNESS = '''extends Node
class FakePlayer:
	var data := {"score": 0}
class FakeGame:
	var game_title := "Test"
	var players := []
	var current_player_index := 0
	var ball := 1
class FakeEv:
	signal game_started
	signal ball_started
	signal ball_ending
	signal game_ended
class FakeHw:
	signal sw_active(sw)
	var sw_test_active := false
class FakeModes extends Node:
	var all_modes := {"high_score_entry": 1}
class FakeData extends Node:
	var classic_scores := {"grand_champ": {"inits": "TOP", "score": 5000}, "high_score1": {"inits": "TWO", "score": 100}}
class FakeEntry extends Node:
	var initials := ""
var here := "."
var _Game := FakeGame.new()
var _Ev := FakeEv.new()
var _Hw := FakeHw.new()
var _Modes := FakeModes.new()
var data := FakeData.new()
var dir := "."
var pr_game = null
var cp_game := false
var lv_hc_on := false
var co_game := 0
var game_on := false
var ball_live := false
var page_open := false
var pr_open := false
var at_cur := -1
var co_until := 0.0
var nm_http = null
func nm_tick() -> void: pass
func nm_json() -> String: return ""
func nm_forget(_w) -> void: pass
func nm_answered(_a, _b, _c, _d) -> void: pass
func nm_game_start() -> void: pass
func nm_turn(_p) -> void: pass
func _nm_join() -> void: pass
func st_up() -> bool: return false
func _screen() -> Vector2: return Vector2(640, 360)      # a headless window is 64x64
func plog(s: String) -> void: print("LOG ", s)
func co_count_name_ok(_n) -> bool: return true
%(code)s
func _process(_d) -> void:
	if feed_http != null: _feed_tick()
	if ph_http != null: ph_tick()
func wait(s: float) -> void: await get_tree().create_timer(s).timeout
func until(f: Callable) -> void:
	for i in 500:
		if f.call(): return
		await wait(0.02)
	print("BAD never: ", f)
func mode(n: String) -> Node:
	var m: Node = FakeEntry.new() if n == "high_score_entry" else Node.new()
	m.name = n
	_Modes.add_child(m)
	return m
func drop(n: String) -> void:
	var m := _Modes.get_node(n)
	_Modes.remove_child(m)
	m.free()
func up() -> bool: return ph_show_at > 0 and ph_layer.visible
func game(scores: Array) -> void:
	drop("attract")
	_Ev.game_started.emit()
	game_on = true
	for s in scores:
		var p := FakePlayer.new()
		p.data["score"] = s
		_Game.players.append(p)
	await wait(0.1)
	if up(): print("BAD a photo in a game")
func over() -> void:
	_Game.players = []
	game_on = false
	_Ev.game_ended.emit()
	mode("attract")
func table(a: Array) -> void:
	data.classic_scores["grand_champ"] = {"inits": a[0], "score": a[1]}
	data.classic_scores["high_score1"] = {"inits": a[2], "score": a[3]}
func rules() -> void:
	var was := [["A", 50], ["B", 40]]
	print("NEW ", [ph_new(was, [["", 60], ["A", 50]], [60], []), ph_new(was, [["C", 60], ["A", 50]], [10, 60], []),
		ph_new(was, [["C", 60], ["A", 50]], [60], [1]), ph_new(was, was, [50, 40], []),
		ph_new(was, [["C", 60], ["D", 60]], [60, 60], []), ph_new(was, [["C", 60], ["A", 50]], [55], []),
		ph_new([["A", 50], ["B", 40]], [["A", 50], ["A", 50]], [50], [])])
	print("STEP ", [ph_step("", "A"), ph_step("A", "AB"), ph_step("AB", "A"), ph_step("AB", ""), ph_step("", "BUGS"),
		ph_step("AAAAA", "BUGS")])
	print("READ ", [ph_read(""), ph_read("<html>"), ph_read("PADPHOTOS1 7"), ph_read("PADPHOTOS1 7 0\\n"),
		ph_read("PADPHOTOS1 7 2\\n0123456789ab\\nshort\\nzzzzzzzzzzzz\\nba9876543210\\n")])
func _ready() -> void:
	rules()
	data.name = "Data"
	get_tree().root.add_child.call_deferred(data)
	add_child(_Modes)
	mode("attract")
	await wait(0.05)
	_Ev.game_started.connect(func(): game_on = true)
	_feed_join()
	ph_join()
	if OS.get_environment("STORY") == "quiet":
		await wait(1.5)
		print("UP ", ph_layer != null)
		get_tree().quit()
		return
	await until(up)
	print("SIZE ", ph_tex.get_size(), " ", ph_root.size)
	await until(func(): return ph_root.modulate.a == 1.0)
	_Hw.sw_active.emit(3)
	if up(): print("BAD a press left it up")
	await wait(0.3)
	if up(): print("BAD a photo too soon after a press")
	await until(up)
	# two players, both in the table: one enters a name, the other none
	await game([9000, 200])
	table(["", 9000, "TOP", 5000])
	var hs := mode("high_score_entry")
	await wait(0.05)
	for t in ["Z", "ZO", "ZOX", "ZO", "ZOË"]:
		hs.initials = t
		await wait(0.03)
	table(["ZOË", 9000, "TOP", 5000])
	await until(func(): return not ph_said.is_empty() or ph_told == [1])
	hs.initials = ""
	await wait(0.03)
	hs.initials = "BUGS"
	table(["ZOË", 9000, "BUGS", 200])
	await wait(0.1)
	drop("high_score_entry")
	over()
	await until(func(): return ph_said.is_empty())
	await until(up)
	print("FRESH ", ph_id)
	await until(func(): return ph_ids.is_empty())
	print("REMOVED ", up(), " ", ph_tex == null)
	await wait(0.8)
	print("END ", up())
	get_tree().quit()
'''
FAST = {"PH_LIST_MS": 200, "PH_SHOW_MS": 1500, "PH_EVERY_MS": 600, "PH_QUIET_MS": 500, "PH_FADE_MS": 60}


def _godot():
    exe = shutil.which("godot")
    base = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "WinGet", "Packages")
    for d in (os.listdir(base) if not exe and os.path.isdir(base) else []):
        if d.startswith("GodotEngine.GodotEngine"):
            exe = next((os.path.join(base, d, f) for f in os.listdir(os.path.join(base, d))
                        if f.endswith("_console.exe")), None)
    return exe


def _run(tmp_path, port, story, path="/scores", title="Tést & Co"):
    code = _section(LINE + "the score feed", LINE + "PAD-2467") + PHOTOS + _func("_attract")
    for name, ms in FAST.items():
        code = re.sub(r"const %s := \d+" % name, "const %s := %d" % (name, ms), code)
    (tmp_path / "main.gd").write_text(HARNESS % {"code": code}, encoding="utf-8")
    (tmp_path / "main.tscn").write_text('[gd_scene load_steps=2 format=3]\n[ext_resource type="Script" '
                                        'path="res://main.gd" id="1"]\n[node name="m" type="Node"]\n'
                                        'script = ExtResource("1")\n')
    (tmp_path / "project.godot").write_text('config_version=5\n[application]\nconfig/name="t"\n'
                                            'run/main_scene="res://main.tscn"\n[display]\n'
                                            'window/size/viewport_width=640\nwindow/size/viewport_height=360\n')
    (tmp_path / "scorefeed.cfg").write_text("feed http://127.0.0.1:%d%s\ntitle %s\n" % (port, path, title),
                                            encoding="utf-8")
    got = subprocess.run([_godot(), "--path", str(tmp_path), "--audio-driver", "Dummy", "--headless"],
                         capture_output=True, text=True, encoding="utf-8", timeout=90, cwd=str(tmp_path),
                         env=dict(os.environ, STORY=story))
    out = got.stdout + got.stderr
    assert "BAD" not in out and "SCRIPT ERROR" not in out and "Parse Error" not in out, out
    return out


@pytest.fixture
def app():
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (640, 360), (200, 40, 40)).save(buf, "JPEG")

    class H(http.server.BaseHTTPRequestHandler):
        def _say(self, code, body=b""):
            self.send_response(code)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            srv.posts.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            if srv.posts[-1].get("event") == "high_score":
                srv.ids = ["bbbbbbbbbbbb"] + srv.ids
                srv.rev += 1
            self._say(204)

        def do_GET(self):
            srv.gets.append(self.path)
            if srv.off:
                return self._say(404)
            if self.path.startswith("/champions?"):
                return self._say(200, ("PADPHOTOS1 %d %d\n%s\n" % (srv.rev, len(srv.ids), "\n".join(srv.ids))).encode())
            if self.path.startswith("/champions/bbbb"):          # handed out once, then removed in the app
                threading.Timer(0.6, lambda: (srv.ids.clear(), setattr(srv, "rev", srv.rev + 1))).start()
            self._say(200, buf.getvalue())

        def log_message(self, *a):
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    srv.posts, srv.gets, srv.ids, srv.rev, srv.off = [], [], ["aaaaaaaaaaaa"], 1, False
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()


needs_godot = pytest.mark.skipif(not _godot(), reason="Godot is not installed here")


@needs_godot
def test_a_high_score_is_told_and_its_photo_comes_and_goes(tmp_path, app):
    out = _run(tmp_path, app.server_port, "all")
    rows = {ln.split(" ", 1)[0]: ln.split(" ", 1)[1] for ln in out.splitlines() if re.match(r"[A-Z]+ ", ln)}
    assert json.loads(rows["NEW"].replace("<null>", "null")) == [
        [], [[2, "C", 60]], [], [], [[1, "C", 60], [2, "D", 60]], [], [[1, "A", 50]]]
    assert rows["STEP"] == "[true, true, true, true, false, false]"
    assert rows["READ"].replace("<null>", "null") == \
        '[null, null, null, ["7", []], ["7", ["0123456789ab", "ba9876543210"]]]'
    lists = {g for g in app.gets if g.startswith("/champions?")}
    assert lists == {"/champions?game=%s&scores=table" % urllib.parse.quote("Tést & Co", safe="")}
    assert "/champions/aaaaaaaaaaaa/640x360.jpg" in app.gets
    assert "SIZE (640.0, 360.0) (640.0, 360.0)" in out or "SIZE (640, 360) (640, 360)" in out, out
    told = [p for p in app.posts if p.get("event") == "high_score"]
    assert told == [{"source": "PAD score feed", "v": 1, "event": "high_score", "game": "Tést & Co", "game_number": 1,
                     "player": 1, "initials": "ZOË", "score": 9000}]
    assert "player 2 entered no name" in out
    assert "FRESH bbbbbbbbbbbb" in out and "photos: a new one, bbbbbbbbbbbb" in out
    assert "REMOVED false true" in out and "END false" in out


@needs_godot
@pytest.mark.parametrize("off", ["404", "no app", "another server"])
def test_no_photos_in_the_app_is_nothing_on_the_screen(tmp_path, app, off):
    app.off = True
    port = 1 if off == "no app" else app.server_port
    out = _run(tmp_path, port, "quiet", "/other" if off == "another server" else "/scores")
    assert "UP false" in out and not app.posts
    assert len(re.findall("LOG photos:", out)) == (0 if off == "another server" else 1)
    assert bool(app.gets) == (off == "404")
