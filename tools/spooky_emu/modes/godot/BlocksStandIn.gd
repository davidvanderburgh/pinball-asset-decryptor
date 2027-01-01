# BlocksStandIn.gd - pad_blocks.gd on a stand-in game, for the tests (PAD-2039): no Looney Tunes, no game, a clock
# of its own (unity/BlocksStandIn.cs in GDScript). Run headless by Godot 4.1 or later, in a folder with a
# project.godot (an empty one does):
#
#   godot --headless --path <folder> --script <this file> -- <pad_blocks.gd> <mode folder> <game mode> <switch> ...
#
# plays proof_spkblocks.py's story (a game, a ball, the game's mode starting, then the switches: a name is a hit,
# "drain" a ball draining, "wait:N" N seconds) with the runtime's moments as pad_modes.gd calls them, and prints
# the mode log, then what was left: "END lamps <n> running <n> score <n>".  PAD-2369: "view" prints the open menu and
# the gauge, "video:on" a video mode playing, "video:<won 0|1>:<score>:<paid>" its end.
extends SceneTree

var modes := []
var P = null
var now := 1000.0
var ball_live := false
var in_play := 1
var score := 0
var game_modes_on := []
var lamps := {}
var held := []      # [[coil, until]]
var video := false      # PAD-2369
var later := []         # [[Callable, when]]


# ------------------------------------------------------------------ the host pad_blocks.gd calls
func b_now() -> float:
	return now


func b_log(msg: String) -> void:
	print(msg)


func b_playing() -> bool:
	return ball_live


func b_in_game() -> bool:
	return ball_live


func b_can_start(m: Dictionary) -> bool:
	return ball_live


func b_start(m: Dictionary, why: String) -> void:
	b_log("%s: started by %s" % [m["name"], why])
	start_mode(m)


func b_stop(m: Dictionary, why: String) -> void:
	stop_mode(m, why)


func b_award(points: int) -> int:
	score += points
	return points


func b_balls() -> int:
	return in_play


func b_player() -> int:
	return 1


func b_multiball(m: Dictionary, balls: int, save: int) -> void:
	var have := maxi(1, in_play)
	if balls > have:
		in_play = balls
	b_log("%s: multiball, %d balls asked for (%d in play), ball save %d s" % [m["name"], balls, have, save])


# PAD-2743: the game's own ball save, seconds left; "lose" drains a ball it may save
var saver := 0.0


func b_save_left() -> float:
	return saver


func b_save_set(secs: float) -> void:
	saver = secs
	b_log("GAME SAVER %.1f" % secs)


func b_save_hand() -> void:
	b_log("the ball is the player's to launch")


func b_ball_save(m: Dictionary, secs: int) -> void:
	b_log("%s: ball save %d s" % [m["name"], secs])


func b_game_sound(m: Dictionary, name: String) -> void:
	b_log("%s: blocks %s played" % [m["name"], name])


func b_file_sound(m: Dictionary, name: String) -> void:
	b_log("%s: blocks %s (a file of the mode's own) playing" % [m["name"], name])


func b_music(m: Dictionary, name: String) -> void:
	m["music"] = name if name != "" else m["music0"]
	b_log("%s: music %s" % [m["name"], name if name != "" else "(its own)"])


var made := {}          # PAD-2691: switch -> made; "on:<switch>" / "off:<switch>" steps, and what a wired coil does
var wires := {}         # coil -> [[switch, made]]: "wire:<coil>:<switch>:<0|1>"


func b_switch_on(name: String) -> int:
	return int(made.get(name, -1))


func b_coil(m: Dictionary, name: String, ms: int) -> void:
	for x in wires.get(name, []):
		made[x[0]] = x[1]
	if ms > 0:
		held.append([name, now + ms / 1000.0])
		b_log("%s: coil %s held %d ms" % [m["name"], name, ms])
	else:
		b_log("%s: coil %s pulsed" % [m["name"], name])


func b_hold(m: Dictionary, on: bool) -> void:      # PAD-2367
	b_log("%s: the ball is %s" % [m["name"], "held" if on else "let go"])


func b_heard(m: Dictionary, on: bool) -> void:
	b_log("%s: the game's sounds %s" % [m["name"], "on" if on else "off"])


func b_duck(m: Dictionary, keep: int) -> void:
	b_log("%s: music dips to %d%%" % [m["name"], keep])


func b_paint(name, rgb: int) -> void:
	if rgb < 0:
		lamps.erase(name)
	else:
		lamps[name] = rgb


func b_setting(_m: Dictionary, _key) -> int:      # PAD-2367
	return 0


func b_all_played(_m: Dictionary) -> int:
	return 0


func b_has_lamp(name: String) -> bool:      # PAD-2495
	return name != "noLamp"


func b_game_modes() -> Array:
	return game_modes_on


func b_redraw() -> void:
	pass


# PAD-2369
func b_online_add(m: Dictionary, name: String, n: int) -> void:
	b_log("%s: online %s +%d" % [m["name"], name, n])


func b_flippers() -> void:
	b_log("FLIPPERS " + ("off" if P.flippers_off() else "on"))


func b_video_playing() -> bool:
	return video


func b_menu_hold(_m: Dictionary, on: bool) -> void:
	b_log("HOLD " + ("on" if on else "off"))


func b_clip(_m: Dictionary, file: String, loop: bool) -> void:
	later.clear()
	if file != "" and not loop:
		later.append([P.clip_over, now + 1.0])


func b_game_show(_m: Dictionary, name: String) -> Dictionary:
	if name == "missing":
		return {"why": "the game has no show of that name"}
	var till := [now + 1.0]
	return {"on": func(): return now < till[0], "stop": func(): till[0] = 0.0}


func view() -> void:
	var v = P.menu_view()
	if v != null:
		var rows := []
		for r in v["rows"]:
			rows.append(("*" if r[1] else "") + r[0])
		b_log("MENU %s | %s | %d s" % [v["title"], " | ".join(PackedStringArray(rows)), v["secs"]])
	if P.gauge != null:
		b_log("GAUGE %d of %d %06x" % [P.gauge["lit"], P.gauge["pips"], P.gauge["rgb"]])


# ------------------------------------------------------------------ the stand-in game
func start_mode(m: Dictionary) -> void:
	if m["running"]:
		return
	m["running"] = true
	m["made"] = 0
	m["total"] = 0
	m["left"] = float(m["seconds"])
	m["title"] = m["title0"]
	m["music"] = m["music0"]
	b_log("%s: STARTED (%s)" % [m["name"], ("%d s" % m["seconds"]) if m["seconds"] > 0 else "until the ball ends"])
	if m["blocks"] != null:
		P.started(m)


func stop_mode(m: Dictionary, why: String) -> void:
	if not m["running"]:
		return
	m["running"] = false
	b_log("%s: ended (%s), %d shot(s), total %d" % [m["name"], why, m["made"], m["total"]])
	if m["blocks"] != null:
		P.ended(m, why)


func switch(name: String) -> void:
	if not ball_live:
		return
	if P.menu_down(name):      # PAD-2369
		b_log("BUTTON %s" % name)
		view()
		return
	var ran := {}
	for m in modes:
		ran[m["file"]] = m["running"]
	for m in modes:
		if m["running"] and P.shot(m, name):      # PAD-2495
			continue
		if m["running"] and name in m["shots"]:
			m["made"] += 1
			m["total"] += b_award(m["points"])
			b_log("%s: shot %d on %s" % [m["name"], m["made"], name])
			if m["blocks"] != null:
				P.any_shot(m, name)
	P.switch(name, ran)


func frame(dt: float) -> void:
	saver = maxf(0.0, saver - dt)      # PAD-2743
	for m in modes:
		if m["running"] and m["seconds"] > 0:
			m["left"] -= dt
			if m["left"] <= 0.0:
				stop_mode(m, "time ran out")
	for h in held.duplicate():
		if h[1] <= now:
			held.erase(h)
			b_log("let go of %s" % h[0])
	for k in later.duplicate():      # PAD-2369
		if k[1] <= now:
			later.erase(k)
			k[0].call()
	P.tick()


func wait(secs: float) -> void:
	var end := now + secs
	while now < end:
		now += 0.05
		frame(0.05)


func ball_end() -> void:
	P.ball_end()
	ball_live = false
	for m in modes:
		stop_mode(m, "the ball ended")


func read_mode(path: String) -> Dictionary:
	var k := {}
	for ln in FileAccess.get_file_as_string(path).split("\n"):
		var i := ln.find("=")
		if i > 0:
			k[ln.substr(0, i).strip_edges()] = ln.substr(i + 1).strip_edges()
	var m := {"file": path.get_file(), "running": false, "made": 0, "total": 0, "left": 0.0, "music": "",
		"music0": "", "blocks": null}
	m["name"] = k.get("name", m["file"])
	m["code"] = k.get("code", "")
	m["title"] = k.get("title", m["name"])
	m["title0"] = m["title"]
	m["seconds"] = int(k.get("seconds", "20"))
	m["points"] = int(k.get("points", "1000000"))
	var shots := []
	for w in String(k.get("shots", "")).split(" ", false):
		shots.append(w)
	m["shots"] = shots
	return m


func _init() -> void:
	var args := OS.get_cmdline_user_args()
	if args.size() < 3:
		printerr("usage: -- <pad_blocks.gd> <mode folder> <game mode> <switch> ...")
		quit(2)
		return
	var PadBlocks = load(args[0])
	var folder: String = args[1]
	var files := []
	for fn in DirAccess.get_files_at(folder):
		if fn.ends_with(".mode"):
			files.append(fn)
	files.sort()
	for fn in files:
		var m := read_mode(folder.path_join(fn))
		var blk: String = folder.path_join(fn.get_basename() + ".blk")
		if FileAccess.file_exists(blk):
			m["blocks"] = PadBlocks.parse(FileAccess.get_file_as_string(blk), m["name"])
			if m["blocks"]["err"] != "":
				print("%s: FAIL - its blocks %s cannot be read: %s" % [m["name"], blk.get_file(), m["blocks"]["err"]])
				m["blocks"] = null
		if m["code"] != "":                  # PAD-2495: its own code (pad_code.gd, beside pad_blocks.gd)
			var c = load(args[0].get_base_dir().path_join("pad_code.gd")).new(folder.path_join(m["code"] + ".gd"), m, self)
			if c.err != "":
				print("%s: FAIL - its code %s.gd does not play: %s" % [m["name"], m["code"], c.err])
			else:
				m["code_run"] = c
				m["blocks"] = PadBlocks.parse("", m["name"])
		modes.append(m)
	P = PadBlocks.new()
	P.setup(self, modes)
	P.game_start()
	ball_live = true
	P.ball_start()
	wait(0.5)
	game_modes_on.append(args[2])      # the game's own mode starts once the ball is in play
	wait(0.5)
	for w in args.slice(3):
		if w.begins_with("wait:"):
			wait(float(w.substr(5)))
			continue
		if w.begins_with("swap:"):     # PAD-2746: the file's changed rules, as blkwatch_core.py puts them there
			var live := OS.get_environment("PAD_BLK_DIR").path_join("live_w-1")
			var f := FileAccess.open(live + ".swap", FileAccess.WRITE)
			f.store_string(FileAccess.get_file_as_string(w.substr(5)))
			f.close()
			OS.delay_msec(450)
			wait(0.1)
			b_log("SWAP %s lamps %s" % [FileAccess.get_file_as_string(live + ".done").strip_edges(), ",".join(lamps.keys())])
			continue
		if w.begins_with("on:") or w.begins_with("off:"):     # PAD-2691
			made[w.split(":")[1]] = 1 if w.begins_with("on:") else 0
			continue
		if w.begins_with("wire:"):
			var z := w.split(":")
			wires[z[1]] = wires.get(z[1], []) + [[z[2], int(z[3])]]
			continue
		if w == "tilt":
			ball_live = false
			wait(0.2)
			continue
		if w == "view":                      # PAD-2369
			view()
			continue
		if w.begins_with("video:"):
			var q := w.split(":")
			video = q[1] == "on"
			if not video:
				for m in modes:
					if m["running"] and m["blocks"] != null:
						P.video_done(m, q[1] == "1", int(q[2]), int(q[3]))
						stop_mode(m, "won" if q[1] == "1" else "lost")
			wait(0.2)
			continue
		if w.begins_with("saver:"):           # PAD-2743: the game's own save starts
			saver = float(w.substr(6))
			continue
		if w == "save?":
			b_log("SAVER %.1f lamps %s" % [saver, ",".join(PackedStringArray(lamps.keys()))])
			continue
		if w == "lose":
			if saver > 0.0:
				b_log("GAME saved the ball")
				P.ball_saved()
			else:
				b_log("GAME lost the ball")
				ball_end()
			continue
		if w == "drain":
			in_play -= 1
			if in_play <= 0:
				wait(0.2)
				ball_end()
		else:
			switch(w)
		wait(2.5)
	var on := 0
	for m in modes:
		if m["running"]:
			on += 1
	print("END lamps %d running %d score %d" % [lamps.size(), on, score])
	quit(0)
