# PAD-2495: a mode's own code on a Godot game (Looney Tunes, Legends of Tera's builds, and Barrels of Fun's games).
#
# `code = <name>` in a .mode file names <name>.gd beside it (tools/jjp_emu/MODES.md, "A mode's own code on the other
# makers"). Nothing is built: the game's own Godot reads the file with the mode, and pad_blocks.gd calls its functions
# at the game's moments, the same ones as the Python games' (proc/padcode_proc.py says them all):
#
#   func start(m)   func shot(m, sw)   func scored(m, sw)   func tick(m)   func end(m, why)   func idle(m, sw)
#   func always(m)  func ball(m, what) func game_mode(m, name, started)
#   var place_of = ["name"]   func place(m, name)
#
# A code mode rides on an empty blocks program, so its lamps, words, sounds and flippers are the blocks player's and go
# back to the game the same way. What it remembers is m.my, or variables of the file.
#
# The games are release builds of Godot, and those say nothing about a mistake: a call that does not exist or a place
# past an array's end gives null and the function goes on, and in Barrels of Fun's 4.5 a whole number divided by 0 ends
# the game. So the app's check (codemodes.py) finds both before they are sent, m.div and m.mod take a 0, and a function
# that never returns is seen to here: the game is ended and that file is not played again until it changes.
extends RefCounted

const CALLS := ["start", "shot", "scored", "tick", "end", "idle", "always", "ball", "game_mode", "place"]
const STALL_MS := 2000      # a function that took longer than this: the mode's code is switched off
const STUCK_LOOKS := 20     # the watch's looks, a quarter second apart, at a function that has not returned
const MAX_FAULTS := 5       # this many wrong calls: switched off till the next power-up
const EFFECTS := ["dark", "fill", "chase", "wave", "rise", "drain", "breathe"]
const STUCK_FILE := "user://pad_code_stuck"

var m: Dictionary
var host = null
var file := ""
var path := ""
var err := ""               # why it does not play
var off := ""               # why it is switched off
var faults := 0
var has := {}               # function name -> how many values it takes
var place_of := []
var obj = null
var api = null
var next_tick := 0.0
var next_always := 0.0

# the watch over every mode's code
static var watch: Thread = null
static var leaving := false
static var in_call := ""    # the file one of whose functions runs now
static var serial := 0      # one more at each call


func _init(p: String, mode: Dictionary, h) -> void:
	path = p
	file = p.get_file()
	m = mode
	host = h
	if not FileAccess.file_exists(p):
		err = "there is no such file"
		return
	if _stuck(p):
		err = "one of its functions never returned and the game had to be stopped; it plays again once the file is changed"
		return
	var s = ResourceLoader.load(p, "", ResourceLoader.CACHE_MODE_IGNORE)
	if s == null or not (s is GDScript) or not s.can_instantiate():
		err = "Godot cannot read it: the game's own log names the line (Parse Error)"
		return
	for f in s.get_script_method_list():
		if f["name"] in CALLS:
			has[f["name"]] = f["args"].size()
	obj = s.new()
	var of = obj.get("place_of")
	if has.has("place") and of != null:
		for n in (of if of is Array else [of]):
			place_of.append(str(n))
	if watch == null:
		watch = Thread.new()
		watch.start(_watching)
		var tree = h if h is SceneTree else Engine.get_main_loop()
		tree.root.tree_exiting.connect(_leave)      # a thread left running when the game quits takes it down


# Looks counts, not a clock: a game stopped as a whole (Try it's pause) stops the count too.
static func _watching() -> void:
	var seen := -1
	var looks := 0
	while not leaving:
		OS.delay_msec(250)
		var now := serial
		var who := in_call
		if who == "" or now != seen:
			seen = now
			looks = 0
			continue
		looks += 1
		if looks >= STUCK_LOOKS:
			var f := FileAccess.open(STUCK_FILE, FileAccess.WRITE)
			if f != null:
				f.store_line(FileAccess.get_md5(who) + " " + who.get_file())
				f.close()
			OS.kill(OS.get_process_id())
			return


static func _leave() -> void:
	leaving = true
	watch.wait_to_finish()


static func _stuck(p: String) -> bool:
	return FileAccess.file_exists(STUCK_FILE) \
		and FileAccess.get_file_as_string(STUCK_FILE).get_slice(" ", 0) == FileAccess.get_md5(p)


# One of its functions -> what it returned (null: it has none, or is switched off).
func run(what: String, args: Array = []):
	if off != "" or not has.has(what):
		return null
	var give: Array = [api] + args
	if has[what] < give.size():
		give = give.slice(0, has[what])
	var was := in_call
	var t := Time.get_ticks_msec()
	serial += 1
	in_call = path
	var got = obj.callv(what, give)
	in_call = was
	serial += 1
	if was == "" and Time.get_ticks_msec() - t > STALL_MS:
		switch_off("%s() took %d ms" % [what, Time.get_ticks_msec() - t])
	return got


func fault(msg: String) -> void:
	faults += 1
	host.b_log("%s: %s: %s" % [m["name"], file, msg])
	if faults >= MAX_FAULTS:
		switch_off("%d calls of it were wrong" % faults)


func switch_off(why: String) -> void:
	if off != "":
		return
	off = why
	host.b_log("%s: its code %s is switched off until the next power-up: %s. The mode goes on by its form"
		% [m["name"], file, why])


func attach(player) -> void:
	api = Api.new()
	api._p = player
	api._m = m
	api._c = self
	api._t0 = host.b_now()
	m["blocks"]["names"]["bgm"] = place_of.duplicate()


# What a mode's code is handed as m. Every name is the game's own, as in the form.
class Api extends RefCounted:
	var _p = null
	var _m: Dictionary
	var _c = null
	var _t0 := 0.0
	var my := {}            # whatever the code wants to remember

	func _num(v) -> int:
		if v is int or v is float or v is bool:
			return int(v)
		_c.fault("%s is not a number" % [v])
		return 0

	func _at(kind: String, name) -> int:      # the place of a name in the empty program's list of its kind
		var names: Array = _m["blocks"]["names"][kind]
		var i := names.find(str(name))
		if i < 0:
			names.append(str(name))
			i = names.size() - 1
		return i

	func _file(name) -> int:
		var files: Array = _m["blocks"]["files"]
		if not FileAccess.file_exists(_c.path.get_base_dir().path_join(str(name))):
			_c.fault("no file %s beside the mode" % name)
			return -1
		if not (str(name) in files):
			files.append(str(name))
		return files.find(str(name))

	func _do(stmt: Array) -> void:
		_p.stmt(_m, stmt)

	# -- points and time
	# Points through the game's own scoring; they add to the mode's total.
	func score(points) -> void:
		_do(["score", ["n", _num(points)]])

	# The mode's total of this run.
	func total() -> int:
		return int(_m.get("total", 0))

	# The form's scoring shots made this run, or one switch's hits.
	func hits(sw = null) -> int:
		if sw == null:
			return int(_m.get("made", 0))
		return _m["blocks"]["hits"].get(_at("bsw", sw), 0)

	func seconds_left() -> int:
		return _p.val(_m, ["sl"])

	# The clock to this, 1 or more.
	func set_seconds(seconds) -> void:
		_do(["sett", ["n", maxi(1, _num(seconds))]])

	# More time (less with a minus, never under 1).
	func add_seconds(seconds) -> void:
		var n := _num(seconds)
		if n < 0:
			n = mini(0, maxi(n, 1 - seconds_left()))
		_do(["addt", ["n", n]])

	# Milliseconds since it started.
	func ms() -> int:
		return int((_p.host.b_now() - _t0) * 1000.0)

	# A clock in milliseconds that runs all the time.
	func now() -> int:
		return int(_p.host.b_now() * 1000.0)

	# a / b in whole numbers, and what is left over: 0 when b is 0
	func div(a, b) -> int:
		var n := _num(b)
		return 0 if n == 0 else _num(a) / n

	func mod(a, b) -> int:
		var n := _num(b)
		return 0 if n == 0 else _num(a) % n

	# -- the mode
	# From idle(), always() or place(): start it, if a start rule could.
	func start() -> void:
		_do(["startm"])

	func end() -> void:
		_do(["endm"])

	func running() -> bool:
		return bool(_m["running"])

	func can_start() -> bool:
		return _p.cond(_m, ["can"])

	# Another of your modes, by its file's name without .mode.
	func start_mode(mode) -> void:
		_do(["startn", str(mode)])

	func end_mode(mode) -> void:
		_do(["endn", str(mode)])

	# From place(): the game's own mode runs after all.
	func place_pass() -> void:
		_do(["pass"])

	# One of its rows in the operator menu: its number, or the choice's place (0 is the first).
	func setting(key) -> int:
		return _p.host.b_setting(_m, str(key))

	# -- the screen
	func title(text) -> void:
		_do(["title", str(text), 0, ["n", 0]])

	# Big words on the mode's screen; "" takes them away.
	func words(text, rgb = 0xffffff) -> void:
		_do(["words", str(text), 0, ["n", 0], _num(rgb)])

	# The line under the title; "" takes it away.
	func hud(text) -> void:
		_do(["hud", str(text), 0, ["n", 0]])

	# An award's words, for ms milliseconds.
	func award(text, sub = "", ms = 2000) -> void:
		_do(["award", str(text), 0, ["n", 0], str(sub), _num(ms)])

	# This number in place of the mode's total, until it ends.
	func progress(value) -> void:
		_do(["prog", ["n", _num(value)]])

	# -- the game's things
	# One of the game's sounds.
	func sound(name) -> void:
		_do(["gsnd", _at("bsnd", name)])

	# A sound file beside the mode.
	func file_sound(name) -> void:
		var k := _file(name)
		if k >= 0:
			_do(["snd", k])

	# A music file beside the mode from now on; "" is the form's music again.
	func music(name = "") -> void:
		var k := -1 if str(name) == "" else _file(name)
		if k >= 0 or str(name) == "":
			_do(["music", k])

	func _lamp(name) -> bool:
		if _p.host.b_has_lamp(str(name)):
			return true
		_c.fault("no lamp %s on this game" % name)
		return false

	# A lamp in a colour (0xRRGGBB), flashing this many times a second (0: steady).
	func lamp(name, rgb, flashes = 0) -> bool:
		if not _lamp(name):
			return false
		_do(["lamp", _at("blamp", name), _num(rgb), _num(flashes)])
		return true

	# From the colour it shows now to rgb over ms milliseconds.
	func lamp_fade(name, rgb, ms) -> void:
		if _lamp(name):
			_do(["fade", _at("blamp", name), _num(rgb), _num(ms)])

	# The lamp is the game's again.
	func lamp_off(name) -> void:
		_do(["lampoff", _at("blamp", name)])

	# An effect over a list of lamps, first to last: show 0-7, effect one of EFFECTS. No names: that show is off.
	func lights(show, names = [], effect = "chase", rgb = 0xffffff, rgb2 = 0, ms = 1000, size = 1) -> void:
		if names.is_empty():
			_do(["showoff", _num(show)])
		elif not (effect in EFFECTS):
			_c.fault("m.lights: the effect is one of %s, not %s" % [", ".join(PackedStringArray(EFFECTS)), effect])
		else:
			var ids := []
			for n in names:
				if _lamp(n):
					ids.append(_at("blamp", n))
			_do(["show", _num(show), EFFECTS.find(effect), _num(rgb), _num(rgb2), _num(ms), _num(size), ids])

	# One of the game's own light shows, once.
	func game_show(name) -> void:
		_do(["gshow", _at("bgshow", name)])

	# Pulse a coil (0: its own pulse), or hold it for ms.
	func coil(name, ms = 0) -> void:
		_do(["coil", _at("bcoil", name), _num(ms)])

	func multiball(balls, ball_save = 0) -> void:
		_do(["mb", _num(balls), _num(ball_save)])

	func ball_save(seconds) -> void:
		_do(["save", _num(seconds)])

	# true: no ball moves until you say false or the mode ends.
	func hold_ball(on) -> void:
		_do(["hold", 1 if on else 0])

	# false: the flippers are dead. The mode's end puts them back.
	func flippers(on) -> void:
		_do(["flip", 1 if on else 0])

	# The balls in play.
	func balls() -> int:
		return _p.host.b_balls()

	# false: the game's own sounds are silent. The mode's end puts them back.
	func game_sounds(on) -> void:
		_do(["hear", 1 if on else 0])

	# How much of the music is left under a callout, 0 to 100.
	func music_duck(keep) -> void:
		_do(["duck", _num(keep)])

	# -- the game
	# The player up, 1 to 4 (0: no game).
	func player() -> int:
		return _p._up()

	# Whether the player up has played that mode of the game's, this game.
	func played(name) -> bool:
		return _p.played.has("%d|%s" % [_p.host.b_player(), str(name)])

	# A saved number: a player's (1 to 4) or everyone's (0).
	func saved_get(key, player = 0, default = 0) -> int:
		return int(default) if _p.store == null else _p.store.get_value(str(key), _num(player), _num(default))

	# Save a number over games and power cycles.
	func saved_put(key, value, player = 0) -> void:
		if _p.store != null:
			_p.store.put(str(key), _num(player), _num(value))

	# A line in the log, with the mode's name.
	func log(text) -> void:
		_p.host.b_log("%s says: %s" % [_m["name"], str(text)])
