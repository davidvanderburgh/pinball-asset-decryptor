"""PAD-2467: the players' names on the Godot games (Spooky, Barrels of Fun).  pad_modes.gd's own names and score feed
sections, run in Godot itself (skipped where there is none) against a server that answers as the app does."""
import http.server
import json
import os
import re
import shutil
import subprocess
import threading

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GD = os.path.join(ROOT, "tools", "spooky_emu", "modes", "godot", "pad_modes.gd")
SRC = open(GD, encoding="utf-8").read()


def _section(start, end):
    a = SRC.index(start)
    return SRC[a:SRC.index(end, a)]


def _func(name):
    return re.search(r"(?ms)^(static )?func %s\(.*?(?=^\S)" % re.escape(name), SRC).group(0)


def test_the_answer_is_asked_for_and_the_names_are_in_the_feed():
    feed = _section("# ------------------------------------------------------------------ the score feed",
                    "# ------------------------------------------------------------------ PAD-2467")
    assert '"X-PAD-Names: 1"' in feed and feed.count("nm_json()") == 2
    assert "nm_tick()" in feed and "nm_answered(it[1], ok, code, body)" in feed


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
var _Game := FakeGame.new()
var _Ev := FakeEv.new()
var dir := "."
var here := "."
var fonts := {}
var pr_game = null
var lv_hc_on := false
var cp_game := false
var co_game := 0
var ac_player: AudioStreamPlayer = null
func plog(s: String) -> void: print("LOG ", s)
func mx_bus(b: String) -> String: return b
func co_count_name_ok(_n) -> bool: return true
%(code)s
func _process(_d) -> void:
	if feed_http != null: _feed_tick()
func wait(s: float) -> void: await get_tree().create_timer(s).timeout
func turn(p: int) -> void:
	_Game.current_player_index = p - 1
	_Ev.ball_started.emit()
	await wait(1.2)
	print("SHOWN ", p, " ", nm_layer != null and nm_layer.visible, " ", nm_who.text if nm_who else "", "|", nm_name.text if nm_name else "")
	if p == int(OS.get_environment("SHOT_AT")):
		await RenderingServer.frame_post_draw
		get_viewport().get_texture().get_image().save_png(OS.get_environment("SHOT"))
func _ready() -> void:
	for bad in ["", "{", "[]", '{"rev":1}', '{"rev":0,"names":["A"]}', '{"rev":1,"names":["",""]}', '{"rev":1,"names":"A"}', '{"rev":"x","names":["A"]}']:
		if nm_read(bad.to_utf8_buffer()) != null: print("BAD TAKEN ", bad)
	if nm_read('{"rev":3,"names":["A"],"voice":"http://x/names/voice/1/"}'.to_utf8_buffer())["voice"] != "": print("BAD PATH")
	if nm_wave(PackedByteArray([1, 2, 3])) != null: print("BAD WAVE")
	_feed_join()
	_Ev.game_started.emit()
	for i in 4:
		var one := FakePlayer.new()
		one.data["score"] = 1000 * (i + 1)
		_Game.players.append(one)
	for p in [1, 1, 2, 3, 4]:
		await turn(p)
	await wait(3.0)
	print("GONE ", not nm_layer.visible)
	_Ev.game_ended.emit()
	await wait(1.0)
	get_tree().quit()
'''


def _godot():
    exe = shutil.which("godot")
    base = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "WinGet", "Packages")
    for d in (os.listdir(base) if not exe and os.path.isdir(base) else []):
        if d.startswith("GodotEngine.GodotEngine"):
            exe = next((os.path.join(base, d, f) for f in os.listdir(os.path.join(base, d))
                        if f.endswith("_console.exe")), None)
    return exe


@pytest.mark.skipif(not _godot(), reason="Godot is not installed here")
def test_a_four_player_game_shows_and_speaks_each_name_once(tmp_path):
    from pinball_decryptor.core import player_names as PN
    import struct
    wav = b"RIFF" + struct.pack("<I", 36 + 4410) + b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 1, 1, 22050, 44100, 2, 16) + \
        b"data" + struct.pack("<I", 4410) + b"\1\2" * 2205
    names = ["Ann", "Bob", "", "Zoë"]
    posts, gets = [], []

    class H(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            posts.append((self.headers.get(PN.HEADER), body))
            out = json.dumps({"rev": 7, "names": names, "show": names, "voice": "/names/voice/7/"},
                             ensure_ascii=False).encode() if self.headers.get(PN.HEADER) else b""
            self.send_response(200 if out else 204)
            if out:
                self.send_header("Content-Length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)

        def do_GET(self):
            gets.append(self.path)
            self.send_response(200)
            self.send_header("Content-Length", str(len(wav)))
            self.end_headers()
            self.wfile.write(wav)

        def log_message(self, *a):
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    code = _section("# ------------------------------------------------------------------ the score feed",
                    "# ------------------------------------------------------------------ PAD-2137")
    code += "".join(_func(f) for f in ("font", "colour", "_screen", "_style", "_fit"))
    (tmp_path / "main.gd").write_text(HARNESS % {"code": code}, encoding="utf-8")
    (tmp_path / "main.tscn").write_text('[gd_scene load_steps=2 format=3]\n[ext_resource type="Script" '
                                        'path="res://main.gd" id="1"]\n[node name="m" type="Node"]\n'
                                        'script = ExtResource("1")\n')
    (tmp_path / "project.godot").write_text('config_version=5\n[application]\nconfig/name="t"\n'
                                            'run/main_scene="res://main.tscn"\n[display]\n'
                                            'window/size/viewport_width=1280\nwindow/size/viewport_height=720\n')
    (tmp_path / "scorefeed.cfg").write_text("feed http://127.0.0.1:%d/scores\nlive\n" % srv.server_port)
    shot = os.environ.get("PAD2467_SHOT", "")
    args = [_godot(), "--path", str(tmp_path), "--audio-driver", "Dummy"] + ([] if shot else ["--headless"])
    got = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", timeout=90, cwd=str(tmp_path),
                         env=dict(os.environ, SHOT=shot, SHOT_AT="4" if shot else "0"))
    srv.shutdown()
    out = got.stdout + got.stderr
    assert "BAD" not in out and "SCRIPT ERROR" not in out and "Parse Error" not in out, out
    assert "SHOWN 1 true PLAYER 1|Ann" in out and "SHOWN 2 true PLAYER 2|Bob" in out, out
    assert "SHOWN 4 true PLAYER 4|Zoë" in out and "GONE true" in out, out
    assert re.findall(r"player (\d)'s turn", out) == ["1", "2", "4"]
    assert re.findall(r"player (\d)'s name is spoken", out) == ["1", "2", "4"]
    assert gets == ["/names/voice/7/1", "/names/voice/7/2", "/names/voice/7/4"]
    head, report = posts[-1]
    assert head is None and report["names"] == names and report["scores"] == [1000, 2000, 3000, 4000]
    assert all(h == "1" for h, _b in posts[:-1])
