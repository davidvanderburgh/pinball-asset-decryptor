# PAD-2529: a made-up Godot game told a story, through the real pad_lights.gd: its events, its sounds, its ticks.
#   <godot> --headless --script godot_lights_harness.gd -- <pad_lights.gd> <folder with scorefeed.cfg> <story>
extends SceneTree


class Audio extends Node:
	var sfx := {}
	var voice_lines := {}

	func play(key: String) -> void:
		for p in get_children():
			if not p.playing:
				p.stream = sfx[key]
				p.play()
				return


class Main extends Node:
	var balls := 0

	func plog(s: String) -> void:
		print(s)

	func _balls_in_play() -> int:
		return balls


var rl = null
var main: Main
var audio: Audio
var story := []
var next_at := 0


func _init() -> void:
	var a := OS.get_cmdline_user_args()
	main = Main.new()
	audio = Audio.new()
	for i in 4:
		audio.add_child(AudioStreamPlayer.new())
	for k in ["se_jackpot_shout", "se_shoot_for_it"]:
		var w := AudioStreamWAV.new()
		var d := PackedByteArray()
		d.resize(8820)
		w.data = d
		w.mix_rate = 22050
		audio.sfx[k] = w
	story = Array(FileAccess.get_file_as_string(a[2]).split("\n", false))
	root.add_child.call_deferred(main)
	root.add_child.call_deferred(audio)
	_play.call_deferred(a[0], a[1].path_join("scorefeed.cfg"))


func _play(gd: String, cfg: String) -> void:
	rl = load(gd).new()
	if not rl.setup(main, cfg, audio):
		quit(0)


func _process(_delta: float) -> bool:
	if rl == null or Time.get_ticks_msec() < next_at:
		if rl != null:
			rl.tick()
		return false
	while not story.is_empty():
		var w: PackedStringArray = story.pop_front().split(" ", false)
		match w[0]:
			"start":
				rl.game()
			"balls":
				main.balls = int(w[1])
			"play", "voice":
				audio.play(w[1])
			"tilt":
				rl.tilt()
			"over":
				rl.over()
			"sleep":
				next_at = Time.get_ticks_msec() + int(w[1])
				return false
	return true
