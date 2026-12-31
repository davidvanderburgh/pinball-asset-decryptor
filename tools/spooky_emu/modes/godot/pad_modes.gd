# pad_modes.gd - PAD's custom mode runtime for Spooky's Godot title, Looney Tunes (Godot 4.1,
# project GDToons) (PAD-1419; the PAD-1387 probe made into the runtime).
#
# The update carries override.cfg beside main.x86_64, which adds this script as one more
# autoload, after the game's own (Logger ... Replay), so Game, Modes, Audio and Warden exist:
#
#   [autoload]
#   PadModes="*/game/code/uptest/pad/pad_modes.gd"
#
# It runs the custom modes in the folder beside it (pad/modes: title.cfg + *.mode, the JJP keys
# tools/jjp_emu/MODES.md describes; the ones this runtime takes are mkspkmodes.py's KEYS):
#
#   start / start_count   the game's switches that start it, and how many hits it takes
#   shots / points        the switches that score while it runs, and what each scores
#   seconds               how long it runs (0: until the ball ends)
#   complete / complete_points   shots that complete it, and the bonus for that
#   sound_start/_shot/_complete/_end   the game's own sounds (Audio.voice_lines: play_voice
#                                      queued; Audio.sfx: play_sfx)
#   title, panel, fonts, colors        a panel of ours over the game's screen, in its fonts
#   handicap / difficulty (title.cfg), use_handicap   PAD-2130: each start scaled for the player up; the
#                                      operator's page (both flipper buttons held 5 s in attract) sets them
#
# Switches: Warden.sw_active (every switch the game sees, after its own events), only while a
# ball is in play (Game.gameplay_active, not tilted, not the switch test).  Points go through
# the game's own Game.score, which applies the playfield multiplier and rounds to 10, as it
# does for the game's own awards.  A mode ends on time, on completion, at the end of the ball,
# on tilt and when the game ends; start counts reset at every new game.  pad/modes/off turns
# them all off.  Mode timers stand still while the game pauses its own (Game.timers_paused).
#
# PADMODES_PORT=<file>: also write the title's port report there (switches, lights, sounds,
# the game's modes, fonts) and, at the first ball of a game, measure the points scale (one
# 1,000-point Game.score) into it.  Log: PAD_MODES_LOG (default /game/tmp/pad_modes.log).
extends Node

const VERSION := "1"
const PLACES := {"top": 0.04, "middle": 0.36, "bottom": 0.68}

var log_path := "/game/tmp/pad_modes.log"
var here := ""
var dir := ""
var all := []          # [{file, name, title, cfg, start, start_count, shots, points, ...}]
var ball_live := false
var shown = null
var panel: CanvasLayer = null
var box: Panel = null
var labels := {}
var fonts := {}
var port_path := ""
var measured := false
var voices := []       # [[key, ticks, starts needed]] our callouts the voice channel has not taken yet
var voice_starts := 0  # clips the voice channel has started (polled)
var voice_last := [null, 0.0]
# start rules (PAD-1424)
var valid_seen := false
var mb_since := 0.0
var mb_was := false
var last_running = null
var extra_seen := -1
var rules_at := 0.0
var trace_lamps := false   # PAD-1508 proof runs: what a lamp_pattern puts, in the log
var video = null           # PAD-1675: the video mode playing (pad_video.gd), if one is
var PadVideo = null
var stock = null           # PAD-2368: the .stock files (pad_stock.gd), when the build has any
var hold = null            # PAD-2487: the game's own modes held off while ours run (pad_hold.gd), when the title can
var own = null             # PAD-2747: the game's own modes on the practice menu (pad_own.gd), when practice is on
var PadBlocks = null       # PAD-2039: modes made of blocks (pad_blocks.gd), loaded when a mode has a .blk
var PadCode = null         # PAD-2495: a mode's own code (pad_code.gd), loaded when a mode has one
var blocks = null          # its player over every blocks mode
var clock_was := 0           # PAD-2392: now_ms, which never goes back
var frame_at := 0.0
var b_lit := {}            # LED -> our colour (0xRRGGBB) a block put there: set again four times a second
var b_lit_at := 0.0
var b_held := []           # [[mode, coil, name, until]]: the coils blocks hold
var lines_label: RichTextLabel = null
# the priority of our LED commands: above the game's shows and modes (5 .. ~400), below its system
# modes (9500+) and the service menu (9750)
const LED_PRI := 1000
const NOT_PLAYFIELD := ["trough", "shooter", "plunge", "launch", "flipper", "eos", "start", "coin", "door", "tilt",
	"slam", "outhole", "drain", "button", "service", "volume", "menu", "eject", "enter", "exit", "up", "down"]


func plog(msg: String) -> void:
	var line := "%s %s" % [Time.get_datetime_string_from_system(), msg]
	print("PADMODES: " + line)
	if trace_in_game:      # PAD-1806: the game's mode lines go in its trace too, on its clock
		trace_buf.append("[mode] %d ms %s" % [Time.get_ticks_msec(), msg])
		if msg.begins_with("game event "):
			_trace_flush()     # at once: a replay waits for the game's own events (spkreplay.py)
	var f: FileAccess
	if FileAccess.file_exists(log_path):
		f = FileAccess.open(log_path, FileAccess.READ_WRITE)
		if f:
			f.seek_end()
	else:
		f = FileAccess.open(log_path, FileAccess.WRITE)
	if f:
		f.store_line(line)
		f.close()


# PAD-2156: the game's autoloads, found by their node and never by their global name, so the one script compiles in
# every game it runs in.  Looney Tunes (GDToons) and the Barrels of Fun games (their "cooper" framework) are the
# same framework a few years apart: Game, Modes, Audio, Switches, Coils, Leds and Flippers are there in both.  The
# board is Looney's Warden and BoF's Fast (Bon Jovi's BICS, PAD-2516); the game's flow signals are on Looney's Game and on BoF's Events.
var _Game = null
var _Modes = null
var _Audio = null
var _Switches = null
var _Coils = null
var _Leds = null
var _Flippers = null
var _Hw = null
var _Ev = null
var _Music = null  # Winchester's own song player (PAD-2358), null on the games whose songs are on Audio.music_player
var host := ""     # "gdtoons" (Looney Tunes) or "cooper" (Barrels of Fun)


func _find_game() -> bool:
	var r := get_tree().root
	for n in ["Game", "Modes", "Audio", "Switches", "Coils", "Leds", "Flippers"]:
		set("_" + n, r.get_node_or_null(n))
	_Hw = r.get_node_or_null("Warden")
	if _Hw != null:
		host = "gdtoons"
		_Ev = _Game
	else:
		_Hw = r.get_node_or_null("Fast")
		if _Hw == null:
			_Hw = r.get_node_or_null("BICS")      # PAD-2516: Bon Jovi's own network boards, with the same switch signals
		_Ev = r.get_node_or_null("Events")
		host = "cooper"
		var mu = r.get_node_or_null("Music")
		if mu is AudioStreamPlayer:
			_Music = mu
	var missing := []
	for n in ["_Game", "_Modes", "_Audio", "_Switches", "_Coils", "_Leds", "_Hw", "_Ev"]:
		if get(n) == null:
			missing.append(n.trim_prefix("_"))
	if not missing.is_empty():
		plog("not this game's framework: no %s autoload; the modes stay off" % ", ".join(missing))
		return false
	return true


func _game_version() -> String:
	return str(_Game.version) if "version" in _Game else str(_Game.get("code_version"))


# every switch's state by number: the board's own list, or (Bon Jovi) what each switch's item says
func _switch_states():
	if "switch_states" in _Hw:
		return _Hw.switch_states
	var out := {}
	for n in _Switches.items:
		out[n] = int(_Switches.items[n].get("state", 0))
	return out


# "after the line that is playing", in the class of the game's own modes: GameMode, or Bon Jovi's GameModeBase
func _play_queued() -> int:
	for c in ProjectSettings.get_global_class_list():
		if str(c["class"]) in ["GameMode", "GameModeBase"]:
			return int(load(c["path"]).PLAY_QUEUED)
	return 1


func _multiplier():
	return _Game.multiplier if "multiplier" in _Game else _Game.get("base_multiplier")


# our colour [r, g, b] on an LED at LED_PRI: Looney's Leds takes the board's opcode and the bytes, BoF's a Color
func _led_on(n: int, c: Array, pri: int = LED_PRI) -> void:
	if pri <= LED_PRI:      # the chat's lights out are over ours, and black either way
		lc_ours[n] = true
	if host == "gdtoons":
		_Leds.enable(n, pri, _Hw.OPCODE_SET_LED, c if ac_hooked or ac_cvd == 0 else ac_rgb(n, c[0], c[1], c[2]), 0, false)
	else:
		var k = c if ac_hooked or ac_cvd == 0 else ac_rgb(n, c[0], c[1], c[2])      # hooked: remapped on its way out
		_Leds.enable(n, pri, Color8(int(k[0]), int(k[1]), int(k[2])), false)


# an LED of ours handed back
func _led_off(n: int, pri: int, deep: bool) -> void:
	lc_ours.erase(n)
	_Leds.disable(n, pri, deep)


# a coil's own pulse, in ms (Looney: its item's pulse_ms; BoF: its FAST param_1)
func _coil_own_ms(c: int) -> int:
	if not _Coils.items.has(c):
		return 0
	var it = _Coils.items[c]
	if it.get("profiles") is Dictionary:      # PAD-2516: Bon Jovi's coils have named pulses, in microseconds
		return int(it["profiles"].get("default", {}).get("fire_time", 0)) / 1000
	var v = it.get("pulse_ms", it.get("param_1", 0))
	if v is int or v is float:
		return int(v)
	if v is String and v.is_valid_int():      # PAD-2156: a Labyrinth coil's param_1 is not always a number
		return v.to_int()
	return 0


func _coil_pulse(c: int, ms: int) -> void:
	if ms > 0 and _Coils.has_method("pulse_ms"):
		_Coils.pulse_ms(c, ms)
	elif not _Coils.has_method("pulse"):      # PAD-2516: Bon Jovi's board times the pulse itself
		_Coils.fire(c)
	else:
		_Coils.pulse(c)


# held on, at pct of full power on Looney (dangerous_hold); BoF's Coils holds at the power the game set for it
func _coil_hold(c: int, pct: int) -> void:
	if _Coils.has_method("dangerous_hold"):
		_Coils.dangerous_hold(c, pct)
	else:
		_Coils.endless_hold(c)


func _ready() -> void:
	if OS.has_environment("PAD_MODES_LOG"):
		log_path = OS.get_environment("PAD_MODES_LOG")
	if not _find_game():
		return
	here = get_script().resource_path.get_base_dir()
	dir = here.path_join("modes")
	if host == "cooper" and not OS.has_environment("PAD_MODES_LOG"):
		log_path = here.path_join("pad_modes.log")      # Barrels of Fun: no /game, the log goes beside the runtime
	process_mode = Node.PROCESS_MODE_ALWAYS
	plog("loaded: PadModes runtime %s from %s, engine %s, game %s %s" % [VERSION,
		get_script().resource_path, Engine.get_version_info().string, _Game.game_title, _game_version()])
	_health()
	bt_setup()                                       # PAD-2373: remote buttons
	_find_fonts()
	load_modes()
	_clips_join()                                    # PAD-2135: random clips
	_snd_join()                                      # PAD-2134: music modes and sounds
	_themes_join()                                   # PAD-2497: themes
	_lights_join()                                   # PAD-2358: light shows on the cabinet's lights
	cp_boot()                                        # PAD-2131: a power on: the row Off
	if OS.has_environment("PADMODES_PORT"):
		port_path = OS.get_environment("PADMODES_PORT")
		write_port()
	_Hw.sw_active.connect(_on_switch)
	_Ev.game_started.connect(_on_game_started)
	_Ev.ball_started.connect(_on_ball_started)
	_Ev.ball_ending.connect(func(): _stop_all("the ball ended", true))
	_Ev.ball_ended.connect(func(): _stop_all("the ball ended", true))
	_Ev.game_ended.connect(func(): _stop_all("the game ended"))
	_Ev.game_ended.connect(_sv_game_end)      # PAD-2133: the last player's saved values
	_Ev.game_started.connect(func(): game_on = true)      # PAD-2130: attract = no game in progress
	_Ev.game_ended.connect(func(): game_on = false)
	if host == "gdtoons":
		_Ev.tilt_warning.connect(_on_tilt)
	else:                 # BoF: a tilt is its own signal (tilt_warning only counts the warnings)
		_Ev.game_tilted.connect(func(): _stop_all("tilt", true))
	# no ball-saved signal: a one-ball save plays the game's ball_save clip (trough.save_balls)
	if _Ev.has_signal("quick_clip"):
		_Ev.quick_clip.connect(_on_quick_clip)
	elif _Ev.get("registered_events") is Dictionary:      # PAD-2516: Bon Jovi tells its modes of a one-ball save by an event
		sv_ear = SaveEar.new()
		sv_ear.rt = self
		# PAD-2488: into its list, first: Winchester's register_event() takes a mode of the game's only, and stopped us here
		var ears: Dictionary = _Ev.registered_events
		ears["evt_ball_save_display"] = [sv_ear] + ears.get("evt_ball_save_display", [])
	_rl_join()         # PAD-2529: room lights, with a feed or without
	_feed_join()       # PAD-2101: the score feed, modes or none
	ph_join()          # PAD-2466: the photos of the high score players
	_board_join()      # PAD-2293: the mode boards, with a feed or without
	_Ev.ball_ending.connect(pr_ball_end)      # PAD-2132: practice mode, the flippers back on
	_Ev.ball_ended.connect(pr_ball_end)
	_Ev.game_ended.connect(st_game_end)      # PAD-2367: the score tables, while the game type is still known
	_Ev.game_ended.connect(pr_game_end)      # after the feed, which posts no practice game
	_trace_join()
	co_ready()         # PAD-2137: co-op's records
	cd_ready()    # PAD-2496
	_Ev.game_ended.connect(co_game_end)
	if lv_hc_on or lv_df_on or co_on or sv_on:     # PAD-2130: the operator's page, in attract
		page_setup()
	elif pr_on or not gt_items.is_empty() or not st_tables.is_empty():      # PAD-2132: practice mode alone; PAD-2367: game types or score tables alone
		page_setup()
	elif snd_rows_on():                   # PAD-2134: the music mode rows alone
		page_setup()
	elif cp_on:                           # PAD-2131: the Prolonged Competition row alone
		page_setup()
	elif ip_on:                           # PAD-2164: the Inactivity Pauses Timers row alone
		page_setup()
	elif qh_on:                           # PAD-2488: the Quiet Hours row alone
		page_setup()
	elif cc_on:                           # PAD-2489: the Captions rows alone
		page_setup()
	elif th_rows_on():                    # PAD-2497: the Theme row alone
		page_setup()
	elif ac_any() or not settings.is_empty():     # PAD-2138: the accessibility rows alone; PAD-2367: the modes' own rows
		page_setup()
	if ip_on:
		ip_join()
	ac_hook_leds()      # PAD-2138: the game's colours and ours
	_Ev.ball_ending.connect(ac_ball_end)
	_Ev.game_started.connect(ac_game_start)
	if not at_items.is_empty():  # PAD-2136: the owner's pictures, clips and text cards, in attract
		at_join()
	plog("PadModes joined the game: %d custom mode(s), %d game modes in Modes.all_modes" % [
		all.size(), _Modes.all_modes.size()])


# PAD-2529: room lights (pad_lights.gd, staged with a scorefeed.cfg)
var rl = null


func _rl_join() -> void:
	var p := dir.path_join("scorefeed.cfg")
	var src := here.path_join("pad_lights.gd")
	if not FileAccess.file_exists(p) or not FileAccess.file_exists(src):
		return
	rl = load(src).new()
	if not rl.setup(self, p, _Audio):
		rl = null
		return
	_Ev.game_started.connect(rl.game)
	_Ev.game_ended.connect(rl.over)
	if host == "gdtoons":
		_Ev.tilt_warning.connect(func(tilted, _times):
			if tilted:
				rl.tilt())
	else:
		_Ev.game_tilted.connect(rl.tilt)


# ------------------------------------------------------------------ the mode files
func load_modes() -> void:
	all = []
	blocks = null
	if not DirAccess.dir_exists_absolute(dir):
		plog("no mode folder %s: no custom modes" % dir)
		return
	if FileAccess.file_exists(dir.path_join("off")):
		plog("%s/off is there: custom modes are off" % dir)
		return
	trace_lamps = FileAccess.file_exists(dir.path_join("trace_lamps"))
	place_trace = FileAccess.file_exists(dir.path_join("trace_place"))
	var title := {}
	if FileAccess.file_exists(dir.path_join("title.cfg")):
		title = parse(FileAccess.get_file_as_string(dir.path_join("title.cfg")))
	load_levels(title)      # PAD-2130
	if host == "cooper" and str(title.get("trace_game", "")) != "":
		trace_key = str(title["trace_game"])      # PAD-2376
	co_style = title.duplicate()      # PAD-2137: co-op's panel in title.cfg's fonts and colours
	at_setup(title)         # PAD-2136
	var files := []
	for fn in DirAccess.get_files_at(dir):
		if fn.ends_with(".mode"):
			files.append(fn)
	files.sort()
	for fn in files:
		var cfg := parse(FileAccess.get_file_as_string(dir.path_join(fn)), title)   # title.cfg's lines and the mode's add up
		var m := {
			"file": fn, "cfg": cfg,
			"name": cfg.get("name", fn.get_basename()),
			"start": switches(fn, "start", cfg.get("start", "")),
			"shots": switches(fn, "shots", cfg.get("shots", "")),
			"start_count": maxi(1, to_int(cfg.get("start_count", "1"))),
			"points": to_int(cfg.get("points", "1000000")),
			"seconds": to_int(cfg.get("seconds", "20")),
			"complete": to_int(cfg.get("complete", "0")),
			"complete_points": to_int(cfg.get("complete_points", "0")),
			"hits": 0, "running": false, "made": 0, "total": 0, "left": 0.0,
		}
		m["title"] = cfg.get("title", m["name"])
		_start_rules(fn, m, cfg)
		_spike2_rules(fn, m, cfg)
		_lamps_coils_balls(fn, m, cfg)
		# PAD-2130: the values as written; each start scales them for the player up
		m["base"] = {"seconds": m["seconds"], "complete": m["complete"], "ball_save": m["ball_save"],
			"mb_save": m["mb_save"], "start_count": m["start_count"]}
		m["hc_off"] = str(cfg.get("use_handicap", "yes")).strip_edges().to_lower() == "no"
		m["online"] = _online_read(fn, str(cfg.get("online", "")))      # PAD-2137: online co-op counts
		m["sides"] = {}
		m["title0"] = m["title"]     # PAD-2039: a run of a blocks mode starts with its own title and music
		m["music0"] = m["music"]
		_load_blocks(fn, m)
		_load_code(fn, m)
		if cfg.get("video_mode", "") != "":     # PAD-1675: a video mode (pad_video.gd)
			if PadVideo == null:
				PadVideo = load(here.path_join("pad_video.gd"))
			m["vmode"] = PadVideo.read_files(dir, cfg["video_mode"])
			m["cooldown"] = maxi(int(m.get("cooldown", 0)), 5)
			var vv: Dictionary = m["vmode"]
			if vv["err"] != "":
				plog("%s: FAIL - video mode %s: %s" % [fn, vv["slug"], vv["err"]])
			else:
				plog("%s: video mode %s (%s): %d picture sheet(s), %d sound(s), %d clip(s); buttons %s" % [fn, vv["slug"],
					vv["title"], vv["pics"], vv["sounds"].size(), vv["clips"].size(), " ".join(PackedStringArray(vv["buttons"]))])
		all.append(m)
		plog("mode %s \"%s\": start %s x%d, shots %s, %d points, %s, complete %d (+%d)" % [fn, m["name"],
			names(m["start"]), m["start_count"], names(m["shots"]), m["points"],
			("%d s" % m["seconds"]) if m["seconds"] > 0 else "until the ball ends",
			m["complete"], m["complete_points"]])
	gt_load(title)      # PAD-2367
	for m in all:
		if m["inside"] == "":
			continue
		for x in all:
			if x != m and str(x["name"]).to_lower() == m["inside"].to_lower():
				m["inside_mode"] = x
		if m["inside_mode"] == null:
			plog("%s: inside %s: no other mode of ours has that name; it can never start" % [m["file"], m["inside"]])
		else:
			plog("%s: runs inside %s (starts only while it runs, ends with it)" % [m["file"], m["inside_mode"]["name"]])
	for m in all:
		m["needs_mode"] = null
		if m["needs"] == "":
			continue
		for x in all:
			if x != m and str(x["name"]).to_lower() == m["needs"].to_lower():
				m["needs_mode"] = x
		if m["needs_mode"] == null:
			plog("%s: start_needs %s: no other mode of ours has that name; it can never start" % [m["file"], m["needs"]])
	plog("%d custom mode(s) from %s" % [all.size(), dir])
	set_load(title)      # PAD-2367
	var lists: bool = all.any(func(x): return x["select"]) or not cd_chars.is_empty()      # PAD-2493: the list is drawn and played by the blocks' menu
	if lists and PadBlocks == null and FileAccess.file_exists(here.path_join("pad_blocks.gd")):
		PadBlocks = load(here.path_join("pad_blocks.gd"))
	if PadBlocks != null:
		blocks = PadBlocks.new()
		blocks.setup(self, all)
		if blocks.modes.is_empty() and not lists:
			blocks = null
	sv_ready()              # PAD-2133: the Saved Progress row and its store
	if FileAccess.file_exists(here.path_join("pad_hold.gd")):      # PAD-2487
		hold = load(here.path_join("pad_hold.gd")).new()
		hold.setup(self, title)
	if FileAccess.file_exists(here.path_join("pad_own.gd")):      # PAD-2747
		own = load(here.path_join("pad_own.gd")).new()
		own.setup(self, title)
	if (blocks != null and blocks.claims()) or (hold != null and hold.on) \
			or all.any(func(x): return not x["in_place"].is_empty()):
		_place_install()
	var ps = load(here.path_join("pad_stock.gd")) if FileAccess.file_exists(here.path_join("pad_stock.gd")) else null
	if ps != null and stock == null:      # PAD-2368: the game's own modes, changed
		stock = ps.new()
		stock.load_files(self, here, dir, _Modes, _Game)


# PAD-2039: a mode made of blocks: its program, <mode>.blk beside the .mode file (pad_blocks.gd reads it)
func _load_blocks(fn: String, m: Dictionary) -> void:
	m["blocks"] = null
	var blk := fn.get_basename() + ".blk"
	if not FileAccess.file_exists(dir.path_join(blk)):
		return
	if PadBlocks == null:
		PadBlocks = load(here.path_join("pad_blocks.gd"))
	if PadBlocks == null:
		plog("%s: FAIL - its blocks %s cannot be read: pad_blocks.gd is missing" % [fn, blk])
		return
	var b: Dictionary = PadBlocks.parse(FileAccess.get_file_as_string(dir.path_join(blk)), m["name"])
	if b["err"] != "":
		plog("%s: FAIL - its blocks %s cannot be read: %s" % [fn, blk, b["err"]])
		return
	m["blocks"] = b
	plog("%s: blocks, %d script(s), %d variable(s), %d timer(s), %d file(s)" % [fn, b["scripts"].size(),
		b["kept"].size(), b["ntimers"], b["files"].size()])


# PAD-2495: a mode with code of its own, <code>.gd beside the .mode file, over an empty blocks program
func _load_code(fn: String, m: Dictionary) -> void:
	m["code_run"] = null
	var code := str(m["cfg"].get("code", "")).strip_edges().get_file()
	if code == "" or m["blocks"] != null:
		return
	if PadBlocks == null:
		PadBlocks = load(here.path_join("pad_blocks.gd"))
	if PadCode == null:
		PadCode = load(here.path_join("pad_code.gd"))
	if PadBlocks == null or PadCode == null:
		plog("%s: FAIL - its code %s.gd cannot be read: pad_code.gd or pad_blocks.gd is missing" % [fn, code])
		return
	var c = PadCode.new(dir.path_join(code + ".gd"), m, self)
	if c.err != "":
		plog("%s: FAIL - its code %s.gd does not play: %s; the mode plays by its form" % [fn, code, c.err])
		return
	m["code_run"] = c
	m["blocks"] = PadBlocks.parse("", m["name"])
	plog("%s: code %s.gd: %s" % [fn, code, " ".join(PackedStringArray(c.has.keys())) if not c.has.is_empty()
		else "no function this runtime calls"])


# PAD-1424: JJP's start rules (MODES.md "Start rules from the game's hook lists")
func _start_rules(fn: String, m: Dictionary, cfg: Dictionary) -> void:
	m["combo"] = switches(fn, "start_combo", cfg.get("start_combo", ""))
	m["combo_seconds"] = maxi(0, to_int(cfg.get("combo_seconds", "5")))     # 0: no time limit (PAD-1508)
	m["start_score"] = to_int(cfg.get("start_score", "0"))
	m["start_on"] = _words(cfg.get("start_on", ""))
	m["start_after"] = _words(cfg.get("start_after", ""))
	m["once"] = cfg.get("start_once", "no")
	m["reset_ball"] = cfg.get("start_count_reset", "game") == "ball"
	m["combo_at"] = 0
	m["combo_time"] = 0.0
	m["ran_ball"] = false
	m["ran_game"] = false
	m["score_fired"] = {}
	if not m["combo"].is_empty() or not m["start_on"].is_empty() or not m["start_after"].is_empty() \
			or m["start_score"] > 0:
		plog("mode %s start rules: on %s; after %s; score %d; combo %s within %d s; once %s; count reset %s" % [
			fn, " ".join(m["start_on"]), " ".join(m["start_after"]), m["start_score"], names(m["combo"]),
			m["combo_seconds"], m["once"], "ball" if m["reset_ball"] else "game"])


static func _lines(cfg: Dictionary, key: String) -> Array:
	var out := []
	for ln in str(cfg.get(key, "")).split("\n"):
		if ln.strip_edges() != "":
			out.append(ln.strip_edges())
	return out


# PAD-1508: Spike 2's rules, the JJP runtime's keys (tools/jjp_emu/MODES.md "Spike 2's rules")
func _spike2_rules(fn: String, m: Dictionary, cfg: Dictionary) -> void:
	m["shot_points"] = []
	for ln in _lines(cfg, "shot_points"):
		var w: Array = Array(ln.replace("\t", " ").split(" ", false))
		var last: String = w[w.size() - 1].replace(",", "").replace("_", "") if w.size() > 1 else ""
		if not last.is_valid_int():
			plog("%s: shot_points %s: wants <switches> <points>; skipped" % [fn, ln])
			continue
		m["shot_points"].append([switches(fn, "shot_points", " ".join(w.slice(0, w.size() - 1))), int(last)])
	m["rising"] = cfg.get("points_ladder", "fixed") == "rising"
	m["end_shots"] = switches(fn, "end_shots", cfg.get("end_shots", ""))
	m["start_max"] = maxi(0, to_int(cfg.get("start_max", "0")))
	m["cooldown"] = maxi(0, to_int(cfg.get("cooldown", "0")))
	m["start_also"] = []
	for ln in _lines(cfg, "start_also"):
		var w: Array = Array(ln.replace("\t", " ").split(" ", false))
		var count := 1
		if w.size() > 1 and str(w[w.size() - 1]).is_valid_int() and int(w[w.size() - 1]) > 0:
			count = mini(99, int(w[w.size() - 1]))
			w = w.slice(0, w.size() - 1)
		m["start_also"].append({"sw": switches(fn, "start_also", " ".join(w)), "count": count, "got": 0})
	if not m["start_also"].is_empty() and m["start"].is_empty():
		plog("%s: start_also adds to start, and there is no start line: ignored" % fn)
		m["start_also"] = []
	var nw: Array = Array(str(cfg.get("start_needs", "")).split(" ", false))
	m["needs_ball"] = nw.size() > 0 and nw[nw.size() - 1] == "ball"
	if nw.size() > 0 and (nw[nw.size() - 1] == "ball" or nw[nw.size() - 1] == "game"):
		nw = nw.slice(0, nw.size() - 1)
	m["needs"] = " ".join(nw)
	m["sound_at"] = []
	for ln in _lines(cfg, "sound_at"):
		var sp: int = ln.find(" ")
		var secs := to_int(ln.substr(0, sp)) if sp > 0 else 0
		if secs <= 0:
			plog("%s: sound_at %s: wants <seconds left> <sound>; skipped" % [fn, ln])
			continue
		m["sound_at"].append({"secs": secs, "sound": ln.substr(sp + 1).strip_edges(), "done": false})
	m["shot_every"] = maxi(0, to_int(cfg.get("sound_shot_every", "0")))
	m["pattern"] = str(cfg.get("lamp_pattern", "")).to_lower()
	m["inside"] = str(cfg.get("inside", "")).strip_edges()
	m["inside_mode"] = null
	m["in_place"] = []      # PAD-2042: in_place_of, the game's modes it starts in place of
	for part in str(cfg.get("in_place_of", "")).split(","):
		if part.strip_edges() != "":
			m["in_place"].append(place_key(part))
		for w in part.split(" ", false):
			m["in_place"].append(place_key(w))
	m["runs_game"] = 0
	m["ended_at"] = 0.0
	wz_rules(fn, m, cfg)      # PAD-2367
	if not (m["shot_points"].is_empty() and m["end_shots"].is_empty() and m["start_also"].is_empty() \
			and m["sound_at"].is_empty()) or m["rising"] or m["start_max"] > 0 or m["cooldown"] > 0 \
			or m["needs"] != "" or m["shot_every"] > 0 or m["pattern"] != "":
		plog("mode %s Spike 2 rules: %d shot_points, ladder %s, end shots %s, start_max %d, cooldown %d s, %d start_also, start_needs %s, %d sound_at, shot sound every %d, lamp pattern %s" % [
			fn, m["shot_points"].size(), "rising" if m["rising"] else "fixed", names(m["end_shots"]),
			m["start_max"], m["cooldown"], m["start_also"].size(),
			(m["needs"] + (" (this ball)" if m["needs_ball"] else " (this game)")) if m["needs"] != "" else "-",
			m["sound_at"].size(), m["shot_every"], m["pattern"] if m["pattern"] != "" else "-"])


const SELECT_SECONDS := 10.0      # PAD-2493: as Stern's (tools/spike2_emu/modes/sdk/mode_file.c)
const SELECT_HELD := 9.0
const SELECT_MAX := 12
const SELECT_RGB := 0xffd24a


# PAD-2493: what ends the mode, the list it is picked from, and its scoring shots' lamps. The last ones are lines PAD
# writes from light_shots and starts_on (tools/mode_ties/ties.py).
func _ends_and_select(fn: String, m: Dictionary, cfg: Dictionary) -> void:
	var w := _words(cfg.get("ends_on", ""))
	m["ends_on"] = w[0] if w.size() > 0 else "drain"
	m["end_event"] = w[1] if w.size() > 1 and w[0] == "event" else ""
	m["select_title"] = str(cfg.get("select_title", "")).strip_edges().substr(0, 32)
	m["select_buttons"] = []
	for b in switches(fn, "select_buttons", cfg.get("select_buttons", "")):
		m["select_buttons"].append(str(_Switches.items[b].name))
	m["select_hold"] = switches(fn, "select_hold", cfg.get("select_hold", ""))
	m["select"] = str(cfg.get("starts_on", "")).strip_edges().to_lower() == "select"
	if m["select"] and m["select_buttons"].size() != 3:
		m["select"] = false
		plog("%s: starts_on = select: no buttons for the list, so its start shot starts it" % fn)
	m["shot_lamps"] = []
	for x in _words(cfg.get("shot_lamps", "")):
		var n := _const_of(_Leds, x)
		if n < 0:
			plog("%s: lamp %s of a scoring shot is not one of this game's LEDs (ignored)" % [fn, x])
		else:
			m["shot_lamps"].append(n)
	var c := Color.html("#" + str(cfg.get("shot_lamp_color", "ffffff")).trim_prefix("#").substr(0, 6))
	m["shot_rgb"] = [int(c.r * 255), int(c.g * 255), int(c.b * 255)]
	m["shot_pattern"] = str(cfg.get("shot_lamp_pattern", "blink")).strip_edges().to_lower()
	m["carried"] = false


# PAD-1424: the game's LEDs at a priority of ours, its coils, its balls (MODES.md "Balls and coils")
func _lamps_coils_balls(fn: String, m: Dictionary, cfg: Dictionary) -> void:
	_ends_and_select(fn, m, cfg)
	m["lamps"] = []
	for w in _words(cfg.get("lamps", "")):
		var n := _const_of(_Leds, w)
		if n < 0:
			plog("%s: lamp %s is not one of this game's LEDs (ignored)" % [fn, w])
		else:
			m["lamps"].append(n)
	var c := Color.html("#" + cfg.get("lamp_color", "ffffff").trim_prefix("#").substr(0, 6))
	m["lamp_rgb"] = [int(c.r * 255), int(c.g * 255), int(c.b * 255)]
	m["lamp_blink"] = clampi(to_int(cfg.get("lamp_blink", "4")), 0, 10)
	var mb := _words(cfg.get("multiball", ""))
	m["mb_balls"] = clampi(to_int(mb[0]), 0, 6) if mb.size() > 0 else 0
	m["mb_save"] = clampi(to_int(mb[1]), 0, 120) if mb.size() > 1 else 10
	m["mb_on"] = switches(fn, "multiball_on", cfg.get("multiball_on", ""))
	m["mb_last"] = str(cfg.get("multiball_until", "")).strip_edges().to_lower() == "last_ball"      # PAD-2367
	m["mb_told"] = false
	m["start_at"] = switches(fn, "start_at", cfg.get("start_at", ""))
	m["launch"] = m["mb_balls"] > 0 and str(cfg.get("auto_launch", "yes")).strip_edges().to_lower() != "no"      # PAD-2367
	m["no_launch"] = m["mb_balls"] > 0 and not m["launch"]
	m["hold"] = str(cfg.get("hold_ball", "no")).strip_edges().to_lower() == "yes"
	m["heard"] = mx_heard(str(cfg.get("game_sounds", "all")))
	m["duck"] = mx_share(str(cfg.get("music_duck", "game")))
	m["mx_heard"] = m["heard"]      # what holds now: its blocks may change both while it runs
	m["mx_duck"] = m["duck"]
	m["hud"] = str(cfg.get("hud", "no")).strip_edges().to_lower() == "yes"
	m["pending"] = ""      # an earned start waiting for a ball on start_at, and whose it is
	m["pending_side"] = 0
	var ab := _words(cfg.get("add_ball", ""))
	m["add_times"] = 1
	if ab.size() > 1 and ab[-1].is_valid_int():
		m["add_times"] = clampi(int(ab[-1]), 1, 6)
		ab.remove_at(ab.size() - 1)
	m["add_ball"] = switches(fn, "add_ball", " ".join(ab))
	m["ball_save"] = clampi(to_int(cfg.get("ball_save", "0")), 0, 120)
	for k in ["coil_start", "coil_shot", "coil_complete"]:
		var w := _words(cfg.get(k, ""))
		m[k] = [_const_of(_Coils, w[0]), to_int(w[1]) if w.size() > 1 else 0, w[0]] if w.size() > 0 else null
	var h := _words(cfg.get("coil_hold", ""))
	m["coil_hold"] = [_const_of(_Coils, h[0]), clampi(to_int(h[1]), 100, 5000) if h.size() > 1 else 1000,
		clampi(to_int(h[2]), 1, 16) if h.size() > 2 else 8, h[0]] if h.size() > 0 else null
	var on: String = cfg.get("coil_hold_on", "shots")
	m["hold_on"] = on if on in ["shots", "start"] else "switches"
	m["hold_sw"] = switches(fn, "coil_hold_on", on) if m["hold_on"] == "switches" else []
	m["holds_ok"] = cfg.get("coil_holds", "off") == "on"
	m["mb_served"] = false
	m["mb_at"] = 0.0
	m["one_since"] = 0.0
	m["added"] = 0
	m["held_until"] = 0.0
	# the mode's own lamps, and the shots' with a colour and pattern of their own; a lamp in both is the shots' (PAD-2493)
	m["lamp_sets"] = [{"lamps": m["lamps"].filter(func(x): return not (x in m["shot_lamps"])), "rgb": m["lamp_rgb"],
			"blink": m["lamp_blink"], "pattern": m["pattern"], "phase": -1, "at": 0.0},
		{"lamps": m["shot_lamps"], "rgb": m["shot_rgb"], "blink": 4, "pattern": m["shot_pattern"], "phase": -1, "at": 0.0}]
	m["started_at"] = 0.0
	# a mode's own files (pad/modes beside the .mode)
	m["sound_channel"] = cfg.get("sound_channel", "fanfare")
	m["music"] = cfg.get("music", "")
	m["picture"] = cfg.get("picture", "")
	m["video"] = cfg.get("video", "")
	m["picture_at"] = _box(cfg.get("picture_at", ""))
	m["video_at"] = _box(cfg.get("video_at", ""))
	m["video_loop"] = cfg.get("video_loop", "yes") != "no"
	m["video_end"] = cfg.get("video_end", "")      # PAD-2492: the clip after the mode has ended
	m["video_end_at"] = _box(cfg.get("video_end_at", cfg.get("video_at", "")))
	m["by_mode"] = _by_mode(m["file"], cfg)
	m["by_now"] = {}
	m["media"] = []
	m["music_player"] = null


# PAD-2492: sound_by_mode, {music mode: {which sound: its file or game sound}}
const BY_MODE_KEYS := ["sound_start", "sound_shot", "sound_complete", "sound_end", "music"]

func _by_mode(fn: String, cfg: Dictionary) -> Dictionary:
	var out := {}
	for ln in _lines(cfg, "sound_by_mode"):
		var w: PackedStringArray = ln.split(" ", false, 2)
		var n := to_int(w[0]) if w.size() > 0 and w[0].is_valid_int() else 0
		if w.size() < 3 or n < 2 or n > 8 or not BY_MODE_KEYS.has(w[1]):
			plog("%s: sound_by_mode %s: not a music mode (2 to 8), a sound and its file; skipped" % [fn, ln])
			continue
		if not out.has(n):
			out[n] = {}
		out[n][w[1]] = w[2].strip_edges()
	return out


static func _box(v: String) -> Array:
	var w := []
	for x in v.split(" ", false):
		w.append(to_int(x) if x.is_valid_int() else -1)
	if w.size() != 4 or w.min() < 0 or w[2] <= 0 or w[3] <= 0:
		return [0, 0, 100, 100]
	return w


# ------------------------------------------------------------------ a mode's own files (PAD-1424)
var media_layer: CanvasLayer = null
var streams := {}


func _is_file(v: String) -> bool:
	return v.get_extension().to_lower() in ["ogg", "wav", "png", "jpg", "jpeg", "ogv", "webm", "mp4"]


# An AudioStream from a file of the mode's own: PCM wav, read here (AudioStreamWAV takes the
# samples).  Godot 4.1 has no Ogg Vorbis loader for a file (load_from_file came in 4.2, and even
# naming it stops this script from parsing), so the check takes wav only on this engine.
func _stream(name: String):
	if streams.has(name):
		return streams[name]
	var path := dir.path_join(name)
	var st = null
	var ext := name.get_extension().to_lower()
	if ext == "wav":
		st = _wav(path)
	if st == null:
		plog("%s: cannot play %s on this engine (%s)" % [name, ext, Engine.get_version_info().string])
	streams[name] = st
	return st


static func _wav(path: String) -> AudioStreamWAV:
	var f := FileAccess.open(path, FileAccess.READ)
	if f == null or f.get_buffer(4).get_string_from_ascii() != "RIFF":
		return null
	f.get_32()
	if f.get_buffer(4).get_string_from_ascii() != "WAVE":
		return null
	var chans := 0
	var rate := 0
	var bits := 0
	while f.get_position() + 8 <= f.get_length():
		var id := f.get_buffer(4).get_string_from_ascii()
		var size := f.get_32()
		if id == "fmt ":
			var fmt := f.get_16()
			chans = f.get_16()
			rate = f.get_32()
			f.get_32()
			f.get_16()
			bits = f.get_16()
			if fmt != 1:
				return null
			f.seek(f.get_position() + size - 16)
		elif id == "data":
			var w := AudioStreamWAV.new()
			w.format = AudioStreamWAV.FORMAT_16_BITS if bits == 16 else AudioStreamWAV.FORMAT_8_BITS
			w.mix_rate = rate
			w.stereo = chans == 2
			var data := f.get_buffer(size)
			if bits == 8:
				for i in data.size():
					data[i] = (data[i] - 128) & 0xff
			w.data = data
			return w
		else:
			f.seek(f.get_position() + size + (size & 1))
	return null


func _sound_file(m: Dictionary, key: String, name: String) -> void:
	var st = _stream(name)
	if st == null:
		return
	var p := AudioStreamPlayer.new()
	p.stream = st
	var ch: String = m["sound_channel"]
	p.bus = mx_bus("voice" if ch == "speech" else ("music" if ch == "music" else "sfx"))
	add_child(p)
	p.finished.connect(p.queue_free)
	p.play()
	if ch == "speech":
		mx_voices.append(p)
	plog("%s: %s %s (a file of the mode's own) playing on the game's %s bus" % [m["name"], key, name, p.bus])


func _music(m: Dictionary, on: bool) -> void:
	if m["music"] == "":
		return
	if on:
		var st = _stream(m["music"])
		if st == null:
			return
		if "loop" in st:
			st.loop = true
		if st is AudioStreamWAV:
			st.loop_mode = AudioStreamWAV.LOOP_FORWARD
			st.loop_end = st.data.size() / (2 if st.format == AudioStreamWAV.FORMAT_16_BITS else 1) / (2 if st.stereo else 1)
		var p := AudioStreamPlayer.new()
		p.stream = st
		p.bus = "music"
		add_child(p)
		p.play()
		m["music_player"] = p
		_Audio.music_player.volume_db = -80.0
		cm_down = true
		_cm_level()
		plog("%s: music %s playing on the game's music bus, the game's own music down" % [m["name"], m["music"]])
		return
	var p = m["music_player"]
	if p == null:
		return
	m["music_player"] = null
	p.stop()
	p.queue_free()
	_Audio.music_player.volume_db = 0.0
	cm_down = false
	_cm_level()
	plog("%s: music %s stopped, the game's own music back" % [m["name"], m["music"]])


# PAD-2492: the clip a mode plays once it has ended, until it is over, END_CLIP_MAX, or another of ours starts
const END_CLIP_MAX := 30.0
var end_clip := {}


func _end_clip(m: Dictionary) -> void:
	if m["video_end"] == "":
		return
	_end_clip_off("another one starts")
	var nodes := []
	var vp := _video_node(m, m["video_end"], m["video_end_at"], false, _media_in(m, nodes))
	nodes.append(vp)
	end_clip = {"m": m, "nodes": nodes, "vp": vp, "until": now_ms() / 1000.0 + END_CLIP_MAX}
	plog("%s: video %s on the screen after its end, at %s" % [m["name"], m["video_end"], m["video_end_at"]])


func _end_clip_off(why: String) -> void:
	if end_clip.is_empty():
		return
	for n in end_clip["nodes"]:
		if is_instance_valid(n):
			n.queue_free()
	plog("%s: the clip after its end is off the screen (%s)" % [end_clip["m"]["name"], why])
	end_clip = {}


func _end_clip_tick() -> void:
	if not is_instance_valid(end_clip["vp"]) or not end_clip["vp"].is_playing():
		_end_clip_off("it has played")
	elif now_ms() / 1000.0 >= end_clip["until"]:
		_end_clip_off("%d s" % int(END_CLIP_MAX))


# What a mode's picture and clip go in: the layer, or all of it but the score's strip (its nodes are added to *nodes*)
func _media_in(m: Dictionary, nodes: Array) -> Array:
	if media_layer == null:
		media_layer = CanvasLayer.new()
		media_layer.layer = 127                      # under the panel (128), over the game
		add_child(media_layer)
	if not (m["hud"] and hud_at.size() == 4):
		return [media_layer, Vector2.ZERO]
	var size := _screen()                    # PAD-2367: the game's score stays in sight
	var free := hud_free(hud_at)
	var box := Control.new()
	box.clip_contents = true
	var off := Vector2(size.x * free[0] / 100.0, size.y * free[1] / 100.0)
	box.position = off
	box.size = Vector2(size.x * free[2] / 100.0, size.y * free[3] / 100.0)
	media_layer.add_child(box)
	nodes.append(box)
	plog("%s: the game's score at %s stays in sight (hud)" % [m["name"], hud_at])
	return [box, off]


func _video_node(_m: Dictionary, file: String, at: Array, loop: bool, into: Array) -> VideoStreamPlayer:
	var v := VideoStreamTheora.new()
	v.file = dir.path_join(file)
	var vp := VideoStreamPlayer.new()
	vp.stream = v
	vp.expand = true
	if "loop" in vp:
		vp.loop = loop
	elif loop:   # PAD-2485: parity: Godot 4.1 (Looney Tunes) has no loop on its video player
		vp.finished.connect(_video_again.bind(vp))
	vp.volume_db = -80.0                         # silent, as on JJP
	into[0].add_child(vp)
	vp.play()
	var tex = vp.get_video_texture()
	var ts := Vector2(tex.get_width(), tex.get_height()) if tex != null and tex.get_width() > 0 else Vector2(16, 9)
	_place(vp, at, _screen(), ts)
	vp.position -= into[1]
	return vp


func _media(m: Dictionary, on: bool) -> void:
	for n in m["media"]:
		if is_instance_valid(n):
			n.queue_free()
	if not m["media"].is_empty():
		plog("%s: picture/video taken off the screen" % m["name"])
	m["media"] = []
	if not on or (m["picture"] == "" and m["video"] == ""):
		return
	var into := _media_in(m, m["media"])
	var layer_in: Node = into[0]
	var off: Vector2 = into[1]
	var size := _screen()
	if m["video"] != "":
		var vp := _video_node(m, m["video"], m["video_at"], m["video_loop"], into)
		m["media"].append(vp)
		plog("%s: video %s on the screen at %s%s" % [m["name"], m["video"], m["video_at"], ", looped" if m["video_loop"] else ", once"])
	if m["picture"] != "":
		var img := Image.load_from_file(dir.path_join(m["picture"]))
		if img == null:
			plog("%s: picture %s could not be read" % [m["name"], m["picture"]])
		else:
			var tr := TextureRect.new()
			tr.texture = ImageTexture.create_from_image(img)
			tr.expand_mode = TextureRect.EXPAND_IGNORE_SIZE
			tr.stretch_mode = TextureRect.STRETCH_KEEP_ASPECT_CENTERED
			layer_in.add_child(tr)
			_place(tr, m["picture_at"], size, Vector2(img.get_width(), img.get_height()))
			tr.position -= off
			m["media"].append(tr)
			plog("%s: picture %s (%dx%d) on the screen at %s" % [m["name"], m["picture"], img.get_width(), img.get_height(), m["picture_at"]])


# PAD-2485: a mode's looped video from its start again, with a fresh stream: an old Godot's ended one stays blank
func _video_again(vp: VideoStreamPlayer) -> void:
	if not is_instance_valid(vp) or not vp.is_inside_tree() or not vp.stream is VideoStreamTheora:
		return
	var v := VideoStreamTheora.new()
	v.file = vp.stream.file
	vp.stream = v
	vp.play()


# fitted in the box (x y w h, percent of the screen), its shape kept, centred
static func _place(c: Control, at: Array, screen: Vector2, own: Vector2) -> void:
	var b := Rect2(screen.x * at[0] / 100.0, screen.y * at[1] / 100.0, screen.x * at[2] / 100.0, screen.y * at[3] / 100.0)
	var k := minf(b.size.x / maxf(own.x, 1.0), b.size.y / maxf(own.y, 1.0))
	var s := own * k
	c.position = b.position + (b.size - s) / 2.0
	c.size = s


# a constant of an autoload by its name as a mode file writes it (Leds.ORBIT_INNER4, Coils.SHAKER)
static func _const_of(node: Object, w: String) -> int:
	var want := w.to_upper()
	var consts := own_consts(node)
	if consts.has(want) and typeof(consts[want]) == TYPE_INT:
		return consts[want]
	var x = node.get(want)      # PAD-2358: Dune's and Winchester's speaker LEDs are vars, a setting turns their order
	if typeof(x) == TYPE_INT and "items" in node and node.items.has(x):
		return x
	return -1


# the constants of the game's own script: ours in its place (ac_hook_leds, vm_hook_coils) has none of them
static func own_consts(node: Object) -> Dictionary:
	var s = node.get_script()
	while s.resource_path == "" and s.get_base_script() != null:
		s = s.get_base_script()
	return s.get_script_constant_map()


static func _words(v: String) -> Array:
	var out := []
	for w in v.replace(",", " ").split(" ", false):
		out.append(w.to_lower())
	return out


# keys a mode file may give on several lines (PAD-1508), newline-joined as the check reads them
const REPEATABLE := {"shot_points": 8, "start_also": 3, "sound_at": 8, "attract_item": 16, "online": 8, "practice_row": 128, "practice_game": 64,
	"progress": 32, "setting": 16, "sound_by_mode": 16}     # online: PAD-2137; progress, setting: PAD-2367; the last: PAD-2492


static func parse(text: String, into: Dictionary = {}) -> Dictionary:
	var d := into.duplicate()
	for raw in text.split("\n"):
		var s := raw.strip_edges()
		if s == "" or s[0] == "#" or s[0] == ";" or s.find("=") < 0:
			continue
		var k := s.substr(0, s.find("=")).strip_edges()
		var v := s.substr(s.find("=") + 1).strip_edges()
		if v.find(" #") >= 0:
			v = v.substr(0, v.find(" #")).strip_edges()
		if REPEATABLE.has(k) and d.has(k) and str(d[k]) != "":
			if str(d[k]).split("\n").size() < REPEATABLE[k]:
				d[k] = str(d[k]) + "\n" + v
		else:
			d[k] = v
	return d


static func to_int(s: String) -> int:
	s = s.replace(",", "").replace("_", "").strip_edges()
	return int(s) if s.is_valid_int() else 0


func switches(fn: String, key: String, v: String) -> Array:
	var out := []
	for w in v.replace(",", " ").split(" ", false):
		var n := find_switch(w)
		if n < 0:
			plog("%s: %s %s is not one of this game's switches (ignored)" % [fn, key, w])
		elif n not in out:
			out.append(n)
	return out


func find_switch(w: String) -> int:
	if w.is_valid_int() and _Switches.items.has(int(w)):
		return int(w)
	for n in _Switches.items:
		if _Switches.items[n].name == w:
			return n
	return -1


func names(l: Array) -> String:
	if l.is_empty():
		return "-"
	var out := []
	for n in l:
		out.append(_Switches.items[n].name)
	return " ".join(out)


# ------------------------------------------------------------------ the game's signals
func _on_game_started() -> void:
	ball_live = false
	cp_game_start()      # PAD-2131: Prolonged Competition, latched before co-op
	co_game_start()      # PAD-2137: Co-op Play as it is now, for this game
	for m in all:
		_stop(m, "")
		m["sides"] = {}
		m["hits"] = 0
		m["combo_at"] = 0
		m["ran_game"] = false
		m["score_fired"] = {}
		m["runs_game"] = 0
		m["ended_at"] = 0.0
		m["pending"] = ""      # PAD-2367
		m["all_got"] = {}
		m["prog_until"] = 0.0
		for a in m["start_also"]:
			a["got"] = 0
	sv_check("a game start")      # PAD-2133: before the saved values are read
	pr_game_start()      # PAD-2132: a practice game when the menu was on a mode
	if blocks != null:
		blocks.game_start()
	cd_new_game()      # PAD-2496
	plog("game_started: start counts reset")


func _on_ball_started(shoot_again) -> void:
	ball_live = true
	if blocks != null:
		blocks.ball_start()
	_carry_on()      # PAD-2493
	if not place_early.is_empty():      # PAD-2042
		_place_early(true)
	plog("ball_started (ball %s of %s, player %d, shoot again %s)" % [_Game.ball, _Game.balls_per_game,
		_Game.current_player_index + 1, shoot_again])
	valid_seen = false
	cd_valid = 0.0      # PAD-2496
	cd_saved = false
	mb_since = 0.0
	mb_was = false
	last_running = null
	extra_seen = -1
	cp_ball(int(_Game.ball))      # PAD-2131: every player's ball n draws alike
	co_ball_start()      # PAD-2137: the team up's progress, and the team scores for 4 s
	for m in all:
		m["ran_ball"] = false
		m["combo_at"] = 0
		if m["reset_ball"]:
			m["hits"] = 0
			for a in m["start_also"]:
				a["got"] = 0
	wz_ball()      # PAD-2367
	pr_ball_start()      # PAD-2132: the pick starts, and this ball is the last
	_event("ball_start")
	if _Game.ball == 1 and not shoot_again:
		_event("first_ball")
	if _Game.ball >= _Game.balls_per_game and _extra_left() <= 0:
		_event("last_ball")
	if port_path != "" and not measured:
		measured = true
		var before = _score()
		var got = _Game.score(1000)
		plog("points scale: Game.score(1000) scored %s (score %s -> %s, multiplier %s)" % [
			got, before, _score(), _multiplier()])
		write_port(got)


func _on_tilt(tilted, _times) -> void:
	if tilted:
		_stop_all("tilt", true)


# Every mode of ours ends; with *ball* (a ball is over, the game is not) one with ends_on = clock runs on (PAD-2493)
func _stop_all(why: String, ball := false) -> void:
	if ball_live and blocks != null:      # PAD-2039: once a ball (ball_ending, then ball_ended)
		fl_ending = true      # PAD-2369
		blocks.ball_end()
		_fl_back(false)
		fl_ending = false
	if ball_live and cd_valid > 0.0:      # PAD-2496
		cd_count("longest_ball", _Game.current_player_index, int(now_ms() / 1000.0 - cd_valid))
	ball_live = false
	sel_want = []
	if blocks != null:
		blocks.list_close(why)
	for m in all:
		if ball and m["carried"]:
			continue
		if ball and m["running"] and m["ends_on"] == "clock" and m["seconds"] > 0 and m["left"] > 0.0 \
				and (video == null or not is_same(video.m, m)):
			_carry(m)
		else:
			_stop(m, why)


# PAD-2493: ends_on = clock: the ball is over and m is not. Its clock runs on; its lights, music, picture and panel leave
# the bonus to the game and come back with the player's next ball.
func _carry(m: Dictionary) -> void:
	m["carried"] = true
	m["mb_served"] = false      # it comes back with one ball
	if hb_by != null and is_same(hb_by, m):
		hb_release("the ball ended")
	if m["ball_save"] > 0 and m["mb_balls"] == 0 and _trough() != null and _trough().ball_save_active \
			and _trough().ball_save_timer <= m["ball_save"] + 2:
		_trough().disable_ball_save()
	if m["blocks"] != null:
		_b_release(m)
	_lamps_off(m)
	_music(m, false)
	_media(m, false)
	_unhold(m)
	plog("%s: the ball ended and it runs on, %d s left (ends_on = clock)" % [m["name"], ceili(m["left"])])
	_shown_next(m)
	draw()


# The next ball: a mode carried over goes on, or ends with another player up
func _carry_on() -> void:
	for m in all:
		if not m["carried"]:
			continue
		var up := int(_Game.current_player_index)
		if up != m["run_player"]:
			_stop(m, "player %d is up" % (up + 1))
			continue
		m["carried"] = false
		plog("%s: goes on in the new ball, %d s left" % [m["name"], ceili(m["left"])])
		mx_tick(0.0)
		for g in m["lamp_sets"]:
			g["phase"] = -1
		_music(m, true)
		_media(m, true)
		shown = m
		draw()


# m has the panel no more: another running mode of ours gets it
func _shown_next(m: Dictionary) -> void:
	if shown == null or not is_same(shown, m):
		return
	shown = null
	for x in all:
		if x["running"] and not x["carried"]:
			shown = x
			return


# PAD-2493: starts_on = select: the modes whose start was just earned (by a hit of switch sw, -1 none), in a list to pick
# from. One that cannot open leaves their counts met: the next hit asks again.
var sel_want := []      # [[mode, why], ...]


func _select(sw: int) -> void:
	var want := sel_want
	sel_want = []
	var items := []
	for x in want:
		var m: Dictionary = x[0]
		var no := "it is running" if m["running"] else ("it waits for its ball" if m["pending"] != "" else _blocked(m))
		if no != "":
			plog("mode list: %s is not listed: %s" % [m["name"], no])
		elif items.size() < SELECT_MAX:
			items.append(x)
	if items.is_empty():
		return
	var no := ""
	if blocks.menu != null:
		no = "a menu is up"
	elif video != null:
		no = "a video mode plays"
	elif not playing():
		no = "no ball is in play"
	else:
		for m in all:
			if m["running"]:
				no = "%s is running" % m["name"]
				break
	var who := ", ".join(items.map(func(x): return x[0]["name"]))
	if no != "":
		plog("mode list: not opened (%s): %s" % [no, who])
		return
	var first: Dictionary = items[0][0]
	var held: bool = sw >= 0 and sw in first["select_hold"] and _balls_in_play() <= 1
	var head := "CHOOSE A MODE"
	for x in items:
		if x[0]["select_title"] != "":
			head = x[0]["select_title"]
			break
	plog("mode list: \"%s\" open on %s: %s (%s)" % [head, str(_Switches.items[sw].name) if sw >= 0 else "-", who,
		"the ball held, the flippers off" if held else "the flippers still flip"])
	var rows := items.map(func(x): return x[0]["title"] if x[0]["title"] != "" else x[0]["name"])
	var all_rows := rows.duplicate()
	for i in rows.size():      # title.cfg's title is every mode's: rows that read the same say the modes' names
		if all_rows.count(rows[i]) > 1:
			rows[i] = items[i][0]["name"]
	blocks.list_open(first, head, rows, SELECT_RGB,
		first["select_buttons"], SELECT_HELD if held else SELECT_SECONDS, held, _picked.bind(items))


func _picked(at: int, items: Array) -> void:
	var m: Dictionary = items[at][0]
	plog("mode list: %s picked" % m["name"])
	for x in items:
		x[0]["hits"] = 0
		for a in x[0]["start_also"]:
			a["got"] = 0
	_earned(m, items[at][1], true)


# PAD-1796: the machine's health counts and crash record, whether or not a mode is set up.  Loading the
# extension (padvm_gd.so, the video modes' engine) starts them; their files go beside this runtime's log.
func _health() -> void:
	var ext := here.path_join("padvm.gdextension")
	if not FileAccess.file_exists(ext):
		return
	OS.set_environment("PAD_HEALTH_DIR", log_path.get_base_dir())
	var st = GDExtensionManager.load_extension(ext)
	if ClassDB.class_exists("PadVM"):
		plog("health: counts to %s" % log_path.get_base_dir())
	else:
		plog("health: the extension did not load (%s): no health counts" % st)


func playing() -> bool:
	return ball_live and _Game.gameplay_active and not _Game.tilted and _Game.current_player != null \
		and not _Hw.sw_test_active


func _on_switch(sw) -> void:
	if (all.is_empty() and not cd_any and not (pr_game != null and pr_game.has("own"))) or not playing() or video != null:     # PAD-1675: a play's buttons are its own; PAD-2747
		return
	if blocks != null and blocks.menu_down(_Switches.items[sw].name):      # PAD-2369: an open menu's button
		return
	var now := now_ms() / 1000.0
	if not valid_seen and _is_playfield(_Switches.items[sw].name):
		valid_seen = true
		cd_valid = now
		_event("valid_playfield")
	_ball_at(sw)      # PAD-2367: a start waiting for a ball here
	var ran := {}      # PAD-2039: which modes ran before the switch
	if blocks != null:
		for m in all:
			ran[m["file"]] = m["running"]
	for m in all:
		if m["running"]:
			if blocks != null and blocks.shot(m, _Switches.items[sw].name):      # PAD-2495: its code took it
				continue
			_running_switch(m, sw)
			var value = _value(m, sw)
			if m["running"] and value != null:
				_shot(m, sw, value)
			if m["running"] and sw in m["end_shots"]:
				_stop(m, "end shot %s" % _Switches.items[sw].name)
			continue
		_combo(m, sw, now)
		var also := _also_hit(m, sw)
		if not m["running"] and sw in m["start"]:
			_fire(m, "start switch %s hit" % _Switches.items[sw].name, true)
		elif also and not m["running"] and m["hits"] >= _need(m):
			_fire(m, "start_also met on %s" % _Switches.items[sw].name, true, false)
	if blocks != null:      # PAD-2039: shot, switch and combo blocks, the lit switch
		blocks.switch(_Switches.items[sw].name, ran)
	if not sel_want.is_empty():      # PAD-2493
		_select(sw)


# ------------------------------------------------------------------ start rules (PAD-1424)
# Why m may not start (or count toward a start) now, or "": start_once, and Spike 2's start_max,
# cooldown and start_needs (PAD-1508).
func _blocked(m: Dictionary) -> String:
	var waits := wk_hold(m["name"]) if pr_game == null else ""      # PAD-2629: another mode has the week; practice is no board run
	if waits != "":
		return waits
	if m["once"] == "ball" and m["ran_ball"]:
		return "already ran this ball (start_once)"
	if m["once"] == "game" and m["ran_game"]:
		return "already ran this game (start_once)"
	if m["start_max"] > 0 and m["runs_game"] >= m["start_max"]:
		return "started %d time(s) this game, its start_max" % m["runs_game"]
	if m["cooldown"] > 0 and m["ended_at"] > 0.0:
		var left: float = m["cooldown"] - (now_ms() / 1000.0 - m["ended_at"])
		if left > 0.0:
			return "cooling down, %d s left" % int(ceil(left))
	if m["needs"] != "":
		var n = m["needs_mode"]
		if n == null:
			return "start_needs names no mode of ours"
		if not (n["ran_ball"] if m["needs_ball"] else n["ran_game"]):
			return "%s has not run this %s (start_needs)" % [n["name"], "ball" if m["needs_ball"] else "game"]
	if m["inside"] != "":
		var p = m["inside_mode"]
		if p == null:
			return "inside names no mode of ours"
		if not p["running"]:
			return "it runs inside %s, which is not running" % p["name"]
	var other := _game_mode(m)
	return "the game's %s is running" % other if other != "" else ""


# PAD-2487: the game's own mode m waits for, or "" (game_modes, hold_multiballs, allow_game_modes)
func _game_mode(m: Dictionary) -> String:
	return hold.busy(m) if hold != null else ""


# start_also (PAD-1508): a hit of one of its lines' switches counts, in any order
func _also_hit(m: Dictionary, sw) -> bool:
	var hit := false
	var i := 0
	for a in m["start_also"]:
		i += 1
		if not (sw in a["sw"]) or a["got"] >= a["count"]:
			continue
		var no := _blocked(m)
		if no != "":
			plog("%s: start_also %s not counted - %s" % [m["name"], _Switches.items[sw].name, no])
			return false
		a["got"] += 1
		hit = true
		plog("%s: start_also %d, %s: %d of %d" % [m["name"], i, _Switches.items[sw].name, a["got"], a["count"]])
	return hit


# A start rule fired for m: one more toward its start_count.
func _fire(m: Dictionary, why: String, is_switch := false, count := true) -> void:
	if m["running"] or m["pending"] != "" or not playing():
		return
	var no := _blocked(m)
	if no != "":
		plog("%s: %s - not counted (%s)" % [m["name"], why, no])
		return
	var need := _need(m)      # PAD-2130: the player up's start count
	if count and m["hits"] < need:
		m["hits"] += 1
		plog("%s: %s (%d of %d)%s" % [m["name"], why, m["hits"], need, co_who()])      # PAD-2137: whose side
	if m["hits"] < need:
		return
	var waiting := 0
	for a in m["start_also"]:
		if a["got"] < a["count"]:
			waiting += 1
	if is_switch and waiting > 0:
		plog("%s: start shots made - waiting for %d start_also line(s)" % [m["name"], waiting])
		return
	_earned(m, why)


# PAD-2367: m's start is earned: it starts now, or with start_at when a ball next hits one of its switches.
func _earned(m: Dictionary, why: String, picked := false) -> void:
	if m["select"] and blocks != null and not picked:      # PAD-2493: listed once every mode has had its look
		if not sel_want.any(func(x): return is_same(x[0], m)):
			sel_want.append([m, why])
		return
	if m["start_at"].is_empty():
		_start(m)
		return
	if m["pending"] != "":
		return
	m["pending"] = why
	m["pending_side"] = co_side(_Game.current_player_index)
	m["hits"] = 0
	for a in m["start_also"]:
		a["got"] = 0
	plog("%s: start (%s) waits for a ball on %s" % [m["name"], why, names(m["start_at"])])


# PAD-2367: a switch hit: the starts waiting for a ball there. One is only for the player (or team) who earned it.
func _ball_at(sw) -> void:
	for m in all:
		if m["pending"] == "" or m["running"] or not (sw in m["start_at"]) or _game_mode(m) != "":
			continue
		var why: String = m["pending"]
		var side := co_side(_Game.current_player_index)
		m["pending"] = ""
		if m["pending_side"] != side:
			var who := "side" if co_game != 0 else "player"
			plog("%s: start (%s) dropped: %s %d earned it, %s %d is up" % [m["name"], why, who, m["pending_side"], who, side])
			continue
		plog("%s: a ball on %s - it starts here" % [m["name"], _Switches.items[sw].name])
		_start(m)


# start_on: ball_start, first_ball, last_ball, valid_playfield, ball_saved, extra_ball, multiball_end
func _event(ev: String) -> void:
	plog("game event %s" % ev)
	if ev == "ball_saved" and blocks != null:      # PAD-2743
		blocks.ball_saved()
	var over := []      # PAD-2493: the ones it ends do not start again on it
	for m in all:
		if m["running"] and m["end_event"] == ev:
			over.append(m["file"])
			_stop(m, "game event %s" % ev)
	for m in all:
		if ev in m["start_on"] and not (m["file"] in over):
			_fire(m, "start_on %s" % ev)


# Bon Jovi's ball save, heard before its own modes and passed on to them
var sv_ear = null
class SaveEar extends RefCounted:
	var rt = null
	var priority := 100000
	func evt_ball_save_display(_args) -> bool:
		rt._event("ball_saved")
		return false


func _on_quick_clip(c, _how = null) -> void:
	if typeof(c) == TYPE_DICTIONARY and str(c.get("clip", "")).ends_with("/ball_save.ogv"):
		_event("ball_saved")


# The trough, the shooter lane, the buttons and the coin door are not the playfield.
static func _is_playfield(n: String) -> bool:
	var words := n.to_lower().replace(" ", "_").replace("-", "_").split("_", false)
	for w in words:
		for x in NOT_PLAYFIELD:
			if w == x or (x.length() > 3 and w.begins_with(x)):
				return false
	return not words.is_empty()


func _combo(m: Dictionary, sw, now: float) -> void:
	var c: Array = m["combo"]
	if c.size() < 2 or m["running"]:
		return
	if m["combo_at"] > 0 and m["combo_seconds"] > 0 and now - m["combo_time"] > m["combo_seconds"]:
		m["combo_at"] = 0
	if c[m["combo_at"]] == sw:
		m["combo_at"] += 1
		m["combo_time"] = now
	elif c[0] == sw:
		m["combo_at"] = 1
		m["combo_time"] = now
	if m["combo_at"] >= c.size():
		m["combo_at"] = 0
		_fire(m, "start_combo made")


func _extra_left() -> int:
	var p = _Game.current_player
	return int(p.data.get("extra_balls_pending", 0)) if p != null else 0


# extra balls earned (only ever goes up in a game), -1 with no player
func _extra_earned() -> int:
	var p = _Game.current_player
	return int(p.data.get("extra_balls_earned", 0)) if p != null else -1


func _balls_in_play() -> int:
	var t = _Modes.access("trough")
	return int(t.num_balls_in_play) if t != null else -1


# the game's modes running now, by their name in Modes.all_modes (the port report's game_modes)
func _running_modes() -> Array:
	var out := []
	for md in _Modes.modes:
		if md == null:
			continue
		for k in _Modes.all_modes:
			if _Modes.all_modes[k] == md:
				out.append(str(k).to_lower())
				break
	return out


# Ten times a second in a ball: the score, extra balls, the balls in play (a multiball's end)
# and the game's running modes (start_after).
func _rules() -> void:
	var now := now_ms() / 1000.0
	if not playing() or now - rules_at < 0.1:
		return
	rules_at = now
	var player: int = _Game.current_player_index
	var score := _score()
	if co_game != 0:      # PAD-2137: the side's, on the side's total
		score = co_side_score(player)
		player = co_side(player)
	for m in all:
		if m["start_score"] > 0 and score >= m["start_score"] and not m["score_fired"].has(player) \
				and _game_mode(m) == "":
			m["score_fired"][player] = true
			_fire(m, "start_score %d reached (%d%s)" % [m["start_score"], score, ", the team's scores" if co_game != 0 else ""])
	var extra := _extra_earned()
	if extra >= 0:
		if extra_seen >= 0 and extra > extra_seen:
			_event("extra_ball")
		extra_seen = extra
	var in_play := _balls_in_play()
	if in_play > 1:
		if mb_since == 0.0:
			mb_since = now
		if now - mb_since >= 0.5:
			mb_was = true
	else:
		mb_since = 0.0
		if mb_was and in_play >= 0 and not (hold != null and hold.any_multiball()):
			mb_was = false
			_event("multiball_end")
	for m in all:      # PAD-2487: game_modes = end
		if m["running"] and hold != null and m["game_modes"] == "end":
			var other := _game_mode(m)
			if other != "":
				_stop(m, "the game's %s started" % other)
	var want := false
	for m in all:
		if not m["start_after"].is_empty():
			want = true
	if not want and not wz_any:
		return
	var running := _running_modes()
	if wz_any:
		wz_look(running)      # PAD-2367
	if last_running != null:
		for ended in last_running:
			if ended in running:
				continue
			for m in all:
				if ended in m["start_after"] or "any" in m["start_after"]:
					_fire(m, "start_after %s ended" % ended)
	last_running = running


# ------------------------------------------------------------------ lamps, coils, balls (PAD-1424)
func _running_switch(m: Dictionary, sw) -> void:
	if sw in m["mb_on"] and not m["mb_served"]:
		_multiball(m)
	if sw in m["add_ball"] and m["added"] < m["add_times"]:
		m["added"] += 1
		plog("%s: add a ball on %s (%d of %d): %s" % [m["name"], _Switches.items[sw].name, m["added"], m["add_times"],
			_add_balls(1)])
		_save(m, maxi(2, m["mb_save"] if m["mb_balls"] > 0 else 2))
	if m["hold_on"] == "switches" and sw in m["hold_sw"]:
		_hold(m)


func _trough():
	return _Modes.access("trough")


func _add_balls(n: int) -> String:
	var t = _trough()
	if t == null:
		return "no trough"
	if _arg_count(t, "add_balls") < 2:     # PAD-2156: Labyrinth's cooper takes the count alone
		return "trough.add_balls(%d) added %s" % [n, t.add_balls(n)]
	return "trough.add_balls(%d) added %s" % [n, t.add_balls(n, host == "gdtoons")]


# how many arguments an object's script method takes (get_method_argument_count is Godot 4.3 up)
static func _arg_count(o: Object, method: String) -> int:
	for md in o.get_method_list():
		if md["name"] == method:
			return (md["args"] as Array).size()
	return -1


func _save(m: Dictionary, secs: int) -> void:
	var t = _trough()
	if t == null:
		return
	t.start_ball_save(secs, true)
	plog("%s: ball save %d s (trough.start_ball_save; active %s)" % [m["name"], secs, t.ball_save_active])


func _multiball(m: Dictionary) -> void:
	var have := maxi(1, _balls_in_play())
	m["mb_served"] = true
	m["mb_seen"] = false
	m["mb_at"] = now_ms() / 1000.0
	m["one_since"] = 0.0
	plog("%s: multiball, %d balls in play wanted, %d now%s" % [m["name"], m["mb_balls"], have,
		(": " + _add_balls(m["mb_balls"] - have)) if m["mb_balls"] > have else ""])
	if m["mb_save"] > 0:
		_save(m, m["mb_save"])


func _coil(m: Dictionary, key: String) -> void:
	var c = m[key]
	if c == null:
		return
	if c[0] < 0:
		plog("%s: %s %s is not one of this game's coils" % [m["name"], key, c[2]])
		return
	var own: int = _coil_own_ms(c[0])
	_coil_pulse(c[0], c[1] if c[1] > 0 and (own <= 0 or c[1] < own) else 0)
	plog("%s: %s pulsed %s (%s ms, its own %d)" % [m["name"], key, c[2], c[1] if c[1] > 0 and c[1] < own else "its own", own])


func _hold(m: Dictionary) -> void:
	var h = m["coil_hold"]
	if h == null:
		return
	if not m["holds_ok"]:
		plog("%s: coil_hold %s refused: title.cfg has no coil_holds = on" % [m["name"], h[3]])
		return
	if h[0] < 0:
		plog("%s: coil_hold %s is not one of this game's coils" % [m["name"], h[3]])
		return
	_coil_hold(h[0], int(h[2] * 100 / 32))
	m["held_until"] = now_ms() / 1000.0 + h[1] / 1000.0
	plog("%s: holding %s for %d ms at %d of 32 (Coils.dangerous_hold %d%%, released by us)" % [m["name"], h[3], h[1], h[2],
		int(h[2] * 100 / 32)])


func _unhold(m: Dictionary) -> void:
	if m["held_until"] <= 0.0:
		return
	m["held_until"] = 0.0
	_Coils.release_hold(m["coil_hold"][0])
	plog("%s: let go of %s" % [m["name"], m["coil_hold"][3]])


# Our colour on the mode's LEDs at LED_PRI, blinking lamp_blink times a second; set again four
# times a second (the game clears every command of its own at each ball start and tilt).
func _lamps_tick(m: Dictionary, now: float) -> void:
	for g in m["lamp_sets"]:
		if not g["lamps"].is_empty():
			_lamp_set(m, g, now)


func _lamp_set(m: Dictionary, g: Dictionary, now: float) -> void:
	# PAD-1508: lamp_pattern solid / blink / pulse (the colour rising and falling, ten steps a
	# second) / chase (one lamp at a time, in the lamps line's order), lamp_blink its rate
	var pat: String = g["pattern"] if g["pattern"] != "" else ("blink" if g["blink"] > 0 else "solid")
	var rate: float = g["blink"] if g["blink"] > 0 else 4.0
	var t: float = now - m["started_at"]
	var phase := 0
	if pat == "blink":
		phase = int(t * rate * 2.0) % 2
	elif pat == "chase":
		phase = int(t * rate) % g["lamps"].size()
	elif pat == "pulse":
		phase = int(t * 10.0)
	if phase == g["phase"] and now - g["at"] < 0.25:
		return
	var first: bool = g["phase"] < 0
	g["phase"] = phase
	g["at"] = now
	var rgb: Array = g["rgb"] if (pat != "blink" or phase == 0) else [0, 0, 0]
	if pat == "pulse":
		var ph: float = fmod(t * rate, 1.0)
		var lv: float = ph * 2.0 if ph < 0.5 else (1.0 - ph) * 2.0
		rgb = [int(g["rgb"][0] * lv), int(g["rgb"][1] * lv), int(g["rgb"][2] * lv)]
	# blend false: the game's controller blends a command with the ones under it by default, and
	# black then shows them (the ball-save lamp stayed lit through our flashes)
	var i := 0
	for n in g["lamps"]:
		_led_on(n, [0, 0, 0] if (pat == "chase" and i != phase) else rgb)
		i += 1
	if trace_lamps and (pat == "pulse" or pat == "chase"):     # proof runs: a trace_lamps file in the mode folder
		plog("%s: lamps %s %s" % [m["name"], pat, ("lit %d" % phase) if pat == "chase" else ("level %s" % [rgb])])
	if first:
		plog("%s: lamps %s lit %s at priority %d, %s%s" % [m["name"], g["lamps"], g["rgb"], LED_PRI, pat,
			(" at %d a second" % rate) if pat != "solid" else ""])


func _lamps_off(m: Dictionary) -> void:
	for g in m["lamp_sets"]:
		for n in g["lamps"]:
			_led_off(n, LED_PRI, true)
	if not (m["lamps"].is_empty() and m["shot_lamps"].is_empty()):
		plog("%s: lamps handed back to the game" % m["name"])


# A multiball of ours ends the mode once one ball is left for 2 s, after its ball save and 3 s more.
func _balls_tick(m: Dictionary, now: float) -> void:
	if not m["mb_served"]:
		return
	if not m.get("mb_seen", false):
		if _balls_in_play() > 1:
			m["mb_seen"] = true
			m["mb_at"] = now
			plog("%s: the balls are in play" % m["name"])
		elif now - m["mb_at"] > 20.0 and m["mb_last"]:      # PAD-2367
			if not m["mb_told"]:
				m["mb_told"] = true
				plog("%s: FAULT - no second ball was served; it plays on with one ball (multiball_until = last_ball)" % m["name"])
		elif now - m["mb_at"] > 20.0:
			_stop(m, "the multiball's balls never came")
		return
	if now - m["mb_at"] < m["mb_save"] + 3:
		return
	if _balls_in_play() <= 1:
		if m["one_since"] == 0.0:
			m["one_since"] = now
		elif now - m["one_since"] >= 2.0 and m["mb_last"]:      # PAD-2367
			if not m["mb_told"]:
				m["mb_told"] = true
				plog("%s: one ball left: it plays on to the last ball (multiball_until = last_ball)" % m["name"])
		elif now - m["one_since"] >= 2.0:
			_stop(m, "one ball left")
	else:
		m["one_since"] = 0.0


func _start(m: Dictionary) -> void:
	if blocks != null:
		blocks.list_close("%s starts" % m["name"])      # PAD-2493
	m["carried"] = false
	if m["blocks"] != null:      # PAD-2039: a run starts with its own title and music
		m["title"] = m["title0"]
		m["music"] = m["music0"]
	m["hits"] = 0
	m["combo_at"] = 0
	m["ran_ball"] = true
	m["ran_game"] = true
	m["pending"] = ""      # PAD-2367
	m["mb_told"] = false
	if not m["all"].is_empty() and wz_got(m).size() >= m["all_need"]:      # PAD-2367: its modes count again from none
		m["all_got"].erase(co_side(_Game.current_player_index))
	m["runs_game"] += 1
	for a in m["start_also"]:
		a["got"] = 0
	for a in m["sound_at"]:
		a["done"] = false
	m["running"] = true
	m["made"] = 0
	m["total"] = 0
	m["mx_heard"] = m["heard"]
	m["mx_duck"] = m["duck"]
	m["started_at"] = now_ms() / 1000.0
	if hold != null:
		hold.begin(m)      # PAD-2487
	if m["hold"]:      # PAD-2367: before anything of the mode's asks for a ball
		hb_hold(m)
	mx_tick(0.0)      # the game's sounds go down before the mode's first one plays
	_end_clip_off("a mode started")      # PAD-2492
	if not m["by_mode"].is_empty():      # PAD-2492: the music mode in use as it starts
		m["by_now"] = m["by_mode"].get(snd_mode, {}) if snd_rows_on() else {}
		m["music"] = m["by_now"].get("music", m["cfg"].get("music", ""))
		if not m["by_now"].is_empty():
			plog("%s: music mode %d: %s" % [m["name"], snd_mode, m["by_now"]])
	_levels(m)      # PAD-2130: the player up's handicap and the difficulty
	m["left"] = float(m["seconds"])
	_online(m, 0, -1)      # PAD-2137: online start
	plog("%s: STARTED (%s)" % [m["name"], ("%d s" % m["seconds"]) if m["seconds"] > 0 else "until the ball ends"])
	bot_log(m, "START (%d s)" % m["seconds"])
	_sound(m, "sound_start")
	m["started_at"] = now_ms() / 1000.0
	m["run_player"] = int(_Game.current_player_index)      # PAD-2293
	cd_count("modes_started", m["run_player"], 1)      # PAD-2496
	m["mb_served"] = false
	m["one_since"] = 0.0
	m["added"] = 0
	for g in m["lamp_sets"]:
		g["phase"] = -1
	_music(m, true)
	_media(m, true)
	_coil(m, "coil_start")
	if m["hold_on"] == "start":
		_hold(m)
	if m["ball_save"] > 0:
		_save(m, m["ball_save"])
	if m["mb_balls"] > 0 and m["mb_on"].is_empty():
		_multiball(m)
	shown = m
	if m.has("vmode") and m["vmode"]["err"] == "" and video == null:     # PAD-1675
		_fl_back(true)      # PAD-2369: the play takes the flippers from here, and gives them back
		var p = PadVideo.new()
		if p.begin(self, m):
			video = p
		else:
			p.free()
	if m["blocks"] != null and blocks != null:
		blocks.started(m)
	draw()


# PAD-1675: a video mode's play ended by itself, won or lost: the mode ends with it
func end_video(m: Dictionary, word: String) -> void:
	if m["blocks"] != null and blocks != null and video != null:      # PAD-2369
		blocks.video_done(m, word == "won", video.res_score, video.res_paid)
	_stop(m, word)


# What a hit of sw pays while m runs: the first shot_points line holding it, else points when it is
# one of the shots; null when it does not score (PAD-1508).
func _value(m: Dictionary, sw):
	for sp in m["shot_points"]:
		if sw in sp[0]:
			return sp[1]
	return m["points"] if sw in m["shots"] else null


func _shot(m: Dictionary, sw, value: int) -> void:
	var got := _award(value * (m["made"] + 1) if m["rising"] else value)
	m["made"] += 1
	m["total"] += got
	plog("%s: shot %d%s on %s: %d points (player score %s)" % [m["name"], m["made"],
		(" of %d" % m["complete"]) if m["complete"] > 0 else "", _Switches.items[sw].name, got, _score()])
	_online(m, 1, sw)      # PAD-2137: online shot
	if m["blocks"] != null and blocks != null:      # PAD-2039
		blocks.any_shot(m, _Switches.items[sw].name)
		if not m["running"]:
			return
	if m["shot_every"] == 0 or m["made"] % m["shot_every"] == 0:
		_sound(m, "sound_shot")
	_coil(m, "coil_shot")
	if m["hold_on"] == "shots":
		_hold(m)
	shown = m
	if m["complete"] > 0 and m["made"] >= m["complete"]:
		var bonus := _award(m["complete_points"]) if m["complete_points"] > 0 else 0
		m["total"] += bonus
		plog("%s: COMPLETED, bonus %d, mode total %d" % [m["name"], bonus, m["total"]])
		_sound(m, "sound_complete")
		_coil(m, "coil_complete")
		_stop(m, "")
		return
	draw()


func _stop(m: Dictionary, why: String) -> void:
	if not m["running"]:
		return
	if video != null and video.m == m:      # PAD-1675: from outside, or its own end
		var p = video
		video = null
		p.finish(why if why != "" else "the mode ended", not (why in ["won", "lost"]))
	m["running"] = false
	m["carried"] = false
	if hold != null:
		hold.over(m)        # PAD-2487
	st_ran(m)           # PAD-2367
	if hb_by == m:
		hb_release("the mode ended")
	m["ended_at"] = now_ms() / 1000.0     # cooldown (PAD-1508)
	# PAD-2137: online won (completed, its end shot, a video mode won, or its clock run out when it has neither an
	# end shot nor shots to finish), then online end
	var won: bool = (why == "" and m["complete"] > 0 and m["made"] >= m["complete"]) or why == "won" \
			or why.begins_with("end shot") or (why == "time ran out" and m["end_shots"].is_empty() and m["complete"] <= 0)
	if won:
		_online(m, 2, -1)
	_online(m, 3, -1)
	for x in all:     # a mode inside this one ends with it (PAD-1508)
		if x["inside_mode"] == m and x["running"]:
			_stop(x, "the mode it runs inside ended")
	if why != "":
		plog("%s: ended (%s), %d shot(s), total %d" % [m["name"], why, m["made"], m["total"]])
		_sound(m, "sound_end")
	bot_log(m, "END (%s): %d shots, total %d" % [why if why != "" else "completed", m["made"], m["total"]])
	if m["blocks"] != null and blocks != null:      # PAD-2039: its end blocks, then what it took goes back
		blocks.ended(m, why)
		_b_release(m)
	cd_count("mode_points", m["run_player"], m["total"])      # PAD-2496: with its end blocks' points
	if won:
		cd_count("modes_won", m["run_player"], 1)
	_feed_result(m, won)      # PAD-2750
	if board_http != null:
		_board_result(m, won)      # PAD-2293
	_lamps_off(m)
	_music(m, false)
	_media(m, false)
	_end_clip(m)      # PAD-2492
	_unhold(m)
	if m["ball_save"] > 0 and m["mb_balls"] == 0 and _trough() != null and _trough().ball_save_active \
			and _trough().ball_save_timer <= m["ball_save"] + 2:
		_trough().disable_ball_save()
	_shown_next(m)
	draw()


func _watch_voices() -> void:
	# our callouts as the game's voice channel takes them (Audio plays a queued one when the
	# one before it finishes; the game may also drop its queue)
	_voice_poll()
	while not voices.is_empty():
		var v = voices[0]
		var vp = _Audio.voice_player
		# one queued behind another clip counts once the channel has started a clip since
		if _Audio.active_voice_key == v[0] and vp != null and vp.playing and vp.stream != null \
				and voice_starts >= v[2]:
			plog("callout %s played on the game's voice channel (%s)" % [v[0], vp.stream.resource_path])
		elif Time.get_ticks_msec() - v[1] > 30000:
			plog("callout %s never played: the game dropped its voice queue" % v[0])
		else:
			return
		voices.pop_front()


func _voice_poll() -> void:
	# counts the clips the voice channel starts: a new stream, or the same one from its start again
	snd_tick()          # PAD-2134: a swap first, so ours counts as the start it replaces
	var vp = _Audio.voice_player
	if vp == null or not vp.playing:
		voice_last = [null, 0.0]
		return
	var pos: float = vp.get_playback_position()
	if vp.stream != voice_last[0] or pos < voice_last[1]:
		voice_starts += 1
	voice_last = [vp.stream, pos]


# ------------------------------------------------------------ PAD-2579: the Modes tab's bot
# In a run Try it watches (PAD_BLK_DIR, only ever set by the emulator) the folder of the watch files has two things more:
# mode.log, each start, end and refusal as Spike 2's runtime writes them, and the bot's triggers <key>.start / <key>.stop.
var bot_dir := OS.get_environment("PAD_BLK_DIR")
var bot_at := 0
var bot_game := -1


func bot_log(m, text: String) -> void:
	if bot_dir == "":
		return
	if m != null and (m.get("blocks") == null or not (m["blocks"] is Dictionary) or m["blocks"].get("watch") == null):
		return
	var title: String = "mode" if m == null else m["blocks"]["watch"]["key"]
	var path := bot_dir.path_join("mode.log")
	var f := FileAccess.open(path, FileAccess.READ_WRITE if FileAccess.file_exists(path) else FileAccess.WRITE)
	if f != null:
		f.seek_end()
		f.store_string("%d [%s] %s\n" % [now_ms(), title, text])


func bot_tick() -> void:
	var t := Time.get_ticks_msec()
	if t - bot_at < 100:
		return
	bot_at = t
	var on := 1 if game_on else 0
	if on != bot_game:
		bot_log(null, "game: in_game %d -> %d" % [maxi(0, bot_game), on])
		bot_game = on
	if blocks == null:
		return
	for m in blocks.watched:
		var p: String = bot_dir.path_join(m["blocks"]["watch"]["key"])
		if FileAccess.file_exists(p + ".stop"):
			DirAccess.remove_absolute(p + ".stop")
			_stop(m, "trigger file")
		if FileAccess.file_exists(p + ".start"):
			DirAccess.remove_absolute(p + ".start")
			var other := _game_mode(m)
			if m["running"]:
				bot_log(m, "not started: it is running")
			elif not playing() or video != null:
				bot_log(m, "not started: no ball is in play")
			elif other != "":
				bot_log(m, "not started: the game's %s is running" % other)
			else:
				_start(m)


func _process(delta: float) -> void:
	if bot_dir != "":
		bot_tick()
	if beat_path != "":
		_beat()             # PAD-2376: on a replay's clock only
	if bt_on:
		bt_tick()           # PAD-2373
	if rl != null:
		rl.tick()           # PAD-2529: before ours takes the place of a game's sound
	snd_tick()          # PAD-2134: ours in place of the game's voice and music
	if hold != null:
		hold.tick()         # PAD-2487
	if ls != null:
		ls.tick()           # PAD-2358
	if not clip_players.is_empty():
		_clip_tick()        # PAD-2358
	if not th_due.is_empty() or not th_wait.is_empty():
		_th_tick()          # PAD-2497
	if not end_clip.is_empty():
		_end_clip_tick()    # PAD-2492
	if ip_on:
		ip_tick()           # PAD-2164
	if qh_on:
		qh_tick()           # PAD-2488: in attract too
	if cc_on:
		cc_tick()           # PAD-2489: likewise
	if page_ready:      # PAD-2130: the operator's page, in attract
		page_tick()
		chooser_tick()
		if pr_on or not gt_items.is_empty():
			pr_tick()      # PAD-2132
	if not st_tables.is_empty():
		st_tick()          # PAD-2367
	if co_in_game or co_until > 0.0:      # PAD-2137
		co_tick()
	if ac_cvd_on or ac_sp_on:      # PAD-2138
		ac_tick()
	if not at_items.is_empty():      # PAD-2136
		at_tick()
	if feed_http != null:
		if feed_live and feed_in_game:      # PAD-2633
			var on := []
			for m in all:
				if m["running"] and not m["carried"]:
					on.append(str(m["name"]))
			_feed_modes(on)
		_feed_tick()
	if ph_http != null:
		ph_tick()           # PAD-2466
	if board_http != null:
		_board_tick()
		_wk_tick()             # PAD-2629
	if not place_early.is_empty() and Time.get_ticks_msec() - place_early_at > 2000:     # PAD-2042
		_place_early(false)
	if trace_in_game:
		_trace_scores_now()      # the game empties its players before game_ended
		if Time.get_ticks_msec() - trace_flushed_at >= TRACE_FLUSH_MS:
			_trace_flush()       # a machine switched off mid-ball keeps all but the last 2 s
	if not voices.is_empty():
		_watch_voices()
	if not all.is_empty():
		_rules()
		if not sel_want.is_empty():
			_select(-1)     # PAD-2493: earned by a score, an event or a mode of the game's
		mx_tick(delta)      # PAD-2367
		al_tick()
		if hb_by != null:
			hb_tick()
	if cd_any:
		cd_pick()      # PAD-2496
		cd_own_save()
	if wz_any or gt_pics:
		wz_draw()      # PAD-2367
	if blocks != null:      # PAD-2039 (blocks' timers run on the clock, as on the other runtimes)
		_b_tick()
		blocks.paused = ip_paused or (_Game.timers_paused and hb_by == null)      # PAD-2495
		blocks.tick()
		_over_tick(b_now())      # PAD-2369
	# PAD-2164: ours wait with the game's. PAD-2367: not while one of ours holds the ball: a game that stops its timers
	# for a ball in a hole (Winchester) would stop the clock that lets it go
	if all.is_empty() or ip_paused:
		return
	# PAD-2493: a mode carried over the ball's end counts on through the bonus, where a game stops its timers
	var stopped: bool = _Game.timers_paused and hb_by == null
	if stopped and not all.any(func(x): return x["carried"]):
		return
	var now := now_ms() / 1000.0
	if blocks != null and not blocks.watched.is_empty():      # PAD-2392: no jump after a pause
		delta = minf(delta, now - frame_at)
		frame_at = now
	for m in all:
		if not m["running"] or (stopped and not m["carried"]):
			continue
		if m["seconds"] > 0 and not (m["mb_served"] and not m["mb_on"].is_empty()):
			m["left"] -= delta
			for a in m["sound_at"]:     # PAD-1508: a sound at N seconds left
				if not a["done"] and a["secs"] < m["seconds"] and m["left"] <= a["secs"]:
					a["done"] = true
					plog("%s: %d s left - sound_at %s" % [m["name"], a["secs"], a["sound"]])
					_sound(m, "sound_at", a["sound"])
			if m["left"] <= 0.0:
				_stop(m, "time ran out")
				continue
		if m["carried"]:
			continue
		_balls_tick(m, now)
		if m["running"]:
			_lamps_tick(m, now)
			if m["held_until"] > 0.0 and now >= m["held_until"]:
				_unhold(m)
	if shown != null and shown["running"] and box != null and co_until == 0.0:
		_timer(shown)


# ------------------------------------------------------------------ handicap and difficulty (PAD-2130)
# tools/jjp_emu/mkjjpmodes.py level_scale is the reference; every runtime works it out the same way
# (padmodes_proc.py on P-ROC).  title.cfg: handicap = on | off | <p1> [p2 p3 p4] (-3 .. 3) and
# difficulty = on | off | very_easy ... extra_hard, both off by default; a mode's use_handicap = no plays
# it as written.  Each start scales the mode's values as written for the player up.  The operator's page
# (both flipper buttons held 5 s in attract) changes them and keeps them in user://pad_settings.cfg, which
# is read after title.cfg, so what the operator saved wins.
const HC_PLAYERS := 4
const HC_TIME := [70, 80, 90, 100, 110, 120, 130]       # -3 .. +3
static var hc_time: Array = HC_TIME      # PAD-2496: title.cfg handicap_levels
var hc_save: Array = [0, 0, 0, 0, 0, 0, 0]      # PAD-2496: handicap_ball_save, seconds, may be minus
const DF_KEYS := ["very_easy", "easy", "medium", "hard", "extra_hard"]
const DF_NAMES := ["Very Easy", "Easy", "Medium", "Hard", "Extra Hard"]
const DF_TIME := [125, 110, 100, 90, 75]                 # Stern's DIFF_TIMER_PCT
const DF_MEDIUM := 2
const PAGE_HOLD := 5.0      # both flipper buttons held this long in attract open the page
const PAGE_IDLE := 20.0     # no press for this long saves and closes it
const SETTINGS_FILE := "user://pad_settings.cfg"
var lv_hc_on := false
var lv_df_on := false
var lv_hc := [0, 0, 0, 0]
var lv_df := DF_MEDIUM
# PAD-2137: title.cfg coop = on | coop | teams puts a Co-op Play row on the page (mkjjpmodes.py COOP_ROW)
const CO_NAMES := ["Off", "Co-op", "Teams"]
const CO_KEYS := ["off", "coop", "teams"]
var co_on := false
var co_def := 1
var co := 1
# PAD-2133: a Saved Progress row (Keep, Clear) when a mode keeps a saved variable (title.cfg saved = 1, the build's)
const SV_NAMES := ["Keep", "Clear"]
const SV_KEYS := ["keep", "clear"]
const SV_ROW := "Saved Progress"
const SV_HELP := "Clear wipes saved mode progress. Clear by default."
const SV_FILE := "user://pad_saved.progress"
var sv_on := false
var sv := 1
var sv_store = null
# PAD-2131: title.cfg competition = on puts a Prolonged Competition row (Off, On; Off by default) on the page,
# Stern's COMPETITION / UNTIL POWERED OFF (mkjjpmodes.py COMP_ROW).  A competition game: no handicap, difficulty
# Medium, no co-op or teams, Godot's random seeded at each ball start, the score feed's "competition".
const CP_NAMES := ["Off", "On"]
const CP_ROW := "Prolonged Competition"
const CP_HELP := "Fair games for all until it is switched off. Off by default."
const CP_SEED := 2131000      # + the ball number: the seed of a competition game's ball
var cp_on := false
var cp := 0
var cp_was := false           # the saved row read On at power on (cp_boot puts it Off)
var cp_game := 0
# PAD-2164: title.cfg idle_pause = on puts an Inactivity Pauses Timers row (Off, On; On by default) on the page,
# Stern's ALLOW INACTIVITY TO PAUSE TIMERS (mkjjpmodes.py IDLE_ROW).  On, in single-ball play, after IP_SECONDS with no
# playfield switch the game's own timers wait (Game.pause_timers(), as its Anvils lock does) and ours with them; the
# next playfield switch runs them on (Game.resume_timers()).  Only a pause of ours is undone.
const IP_NAMES := ["Off", "On"]
const IP_ID := -91      # PAD-2164: the page row id (-9 and -90 are the accessibility rows)
const IP_ROW := "Inactivity Pauses Timers"
const IP_HELP := "Timers wait after 6 seconds with no play. On by default."
const IP_SECONDS := 6.0      # core/idle_pause.py SECONDS
var ip_on := false
var ip := 1
var ip_last := 0.0           # seconds (ticks) of the last playfield switch or ball start
var ip_paused := false       # we paused the timers (so only we resume them)
var ip_game := false         # the game's timers wait with ours (it has pause_timers)
var ip_tried := 0.0          # the last pause_timers() asked, when the game said no (multiball)
var settings_path := SETTINGS_FILE
var game_on := false        # a game in progress (Game.game_started .. Game.game_ended)
var page_ready := false     # the page can open (levels on, both flipper buttons found)
var page_open := false
var page_left := -1         # the flipper buttons' switch numbers
var page_right := -1
var page_down := {}         # switch number -> held
var page_holding := false   # both held in attract, since page_held_at
var page_held_at := 0.0
var page_row := 0
var page_last := 0.0
var page_chord := false
var page_opening := false
var page_flippers_were := false


# title.cfg handicap -> [on, [four levels]], or null when it cannot be read
static func parse_handicap(v: String):
	var w := v.strip_edges().to_lower()
	if w in ["", "off", "no"]:
		return [false, [0, 0, 0, 0]]
	if w in ["on", "yes"]:
		return [true, [0, 0, 0, 0]]
	var got := w.replace(",", " ").replace("\t", " ").split(" ", false)
	if got.size() > HC_PLAYERS:
		return null
	var lv := [0, 0, 0, 0]
	for i in got.size():
		if not got[i].is_valid_int():
			return null
		var x := got[i].to_int()
		if x < -3 or x > 3:
			return null
		lv[i] = x
	return [true, lv]


# title.cfg difficulty -> [on, index], or null when it cannot be read
static func parse_difficulty(v: String):
	var w := v.strip_edges().to_lower()
	if w in ["", "off", "no"]:
		return [false, DF_MEDIUM]
	if w in ["on", "yes"]:
		return [true, DF_MEDIUM]
	for i in DF_KEYS.size():
		if w == DF_KEYS[i] or w == str(DF_NAMES[i]).to_lower():
			return [true, i]
	return null


# PAD-2137: title.cfg coop -> [on, default (1 Co-op, 2 Teams)], or null when it cannot be read
static func parse_coop(v: String):
	var w := v.strip_edges().to_lower()
	if w in ["", "off", "no"]:
		return [false, 1]
	if w in ["on", "yes", "coop", "co-op"]:
		return [true, 1]
	if w in ["teams", "team"]:
		return [true, 2]
	return null


# n seconds (or, with count, a count of shots) at handicap h and difficulty d; 0 stays 0, never below 1
@warning_ignore("integer_division")
static func level_scale(n: int, h: int = 0, d: int = DF_MEDIUM, count := false) -> int:
	if n <= 0:
		return n
	var th: int = hc_time[h + 3]
	var td: int = DF_TIME[d]
	if count:
		th = 200 - th
		td = 200 - td
	return maxi(1, (n * th * td + 5000) / 10000)


# PAD-2496: "a b c d e f" for -3 -2 -1 +1 +2 +3 -> seven numbers with zero for level 0; null when it cannot be read
static func parse_six(v: String, lo: int, hi: int, zero: int):
	var got := v.replace(",", " ").replace("\t", " ").split(" ", false)
	if got.size() != 6:
		return null
	var out := []
	for w in got:
		if not w.is_valid_int() or w.to_int() < lo or w.to_int() > hi:
			return null
		out.append(w.to_int())
	out.insert(3, zero)
	return out


# [handicap, difficulty] for player index p (0 = player 1)
func level_of(p: int) -> Array:
	if cp_game:      # PAD-2131: a competition game: no handicap, Medium
		return [0, DF_MEDIUM]
	var h: int = lv_hc[p] if lv_hc_on and p >= 0 and p < HC_PLAYERS else 0
	var named := nm_level(p)      # PAD-2690: the level that came with the player's name goes before the operator's
	if named != 0:
		h = named
	return [h, lv_df if lv_df_on else DF_MEDIUM]


func _hc_text() -> String:
	var out := PackedStringArray()
	for x in lv_hc:
		out.append("%+d" % x)
	return " ".join(out)


# The levels title.cfg asks for, then the operator's saved choices over them
func load_levels(title: Dictionary) -> void:
	hud_at = hud_parse(str(title.get("hud_at", "")))      # PAD-2367
	var hc = parse_handicap(str(title.get("handicap", "")))
	if hc == null:
		plog("title.cfg handicap = %s: not -3 to 3 for up to 4 players; no handicap" % title.get("handicap"))
		hc = [false, [0, 0, 0, 0]]
	var df = parse_difficulty(str(title.get("difficulty", "")))
	if df == null:
		plog("title.cfg difficulty = %s: not a difficulty; no difficulty" % title.get("difficulty"))
		df = [false, DF_MEDIUM]
	lv_hc_on = hc[0]
	lv_hc = hc[1].duplicate()
	hc_time = HC_TIME      # PAD-2496
	hc_save = [0, 0, 0, 0, 0, 0, 0]
	var hl := str(title.get("handicap_levels", "")).strip_edges()
	if hl != "":
		var six = parse_six(hl, 25, 175, 100)
		if six == null:
			plog("title.cfg handicap_levels = %s: want six percentages, 25 to 175; the usual ones" % hl)
		else:
			hc_time = six
	var hs := str(title.get("handicap_ball_save", "")).strip_edges().to_lower()
	if not hs in ["", "off", "no"]:
		var six = parse_six(hs, -30, 60, 0)
		if six == null:
			plog("title.cfg handicap_ball_save = %s: want six numbers of seconds, -30 to 60; none" % hs)
		else:
			hc_save = six
	lv_df_on = df[0]
	lv_df = df[1]
	var cp = parse_coop(str(title.get("coop", "")))      # PAD-2137
	if cp == null:
		plog("title.cfg coop = %s: want on, off, coop or teams; no co-op" % title.get("coop"))
		cp = [false, 1]
	co_on = cp[0]
	cd_load(title)      # PAD-2496
	co_def = cp[1]
	co = co_def
	sv_on = str(title.get("saved", "0")).strip_edges() == "1"      # PAD-2133
	sv = 1
	cp_on = str(title.get("competition", "")).strip_edges().to_lower() in ["on", "yes"]      # PAD-2131
	cp = 0
	cp_was = false
	cp_game = 0
	ip_on = str(title.get("idle_pause", "")).strip_edges().to_lower() in ["on", "yes"]      # PAD-2164
	ip = 1
	pr_on = str(title.get("practice", "off")).strip_edges().to_lower() == "on"      # PAD-2132
	pr_title = title
	pr_menu = null
	pr_en = 1
	pr_save = 0
	pr_quit = 15
	ac_load(title)      # PAD-2138
	qh_load(title)      # PAD-2488
	cc_load(title)      # PAD-2489
	if not (lv_hc_on or lv_df_on or co_on or cp_on or sv_on or pr_on or ip_on):      # PAD-2164
		return
	var got := {}
	if FileAccess.file_exists(settings_path):
		got = parse(FileAccess.get_file_as_string(settings_path))
	for p in HC_PLAYERS:
		var v := str(got.get("hcap%d" % (p + 1), "")).strip_edges()
		if v.is_valid_int() and v.to_int() >= -3 and v.to_int() <= 3:
			lv_hc[p] = v.to_int()
	if str(got.get("difficulty", "")) in DF_KEYS:
		lv_df = DF_KEYS.find(str(got["difficulty"]))
	if co_on and str(got.get("coop", "")) in CO_KEYS:
		co = CO_KEYS.find(str(got["coop"]))
	cp_was = cp_on and str(got.get("competition", "")) == "on"      # PAD-2131: Off again (cp_boot)
	if ip_on and str(got.get("idle_pause", "")).strip_edges() == "off":      # PAD-2164: missing = On
		ip = 0
	if str(got.get("saved_progress", "")) in SV_KEYS:      # PAD-2133: missing = Clear
		sv = SV_KEYS.find(str(got["saved_progress"]))
	if pr_on:      # PAD-2132
		if str(got.get("practice", "")).strip_edges() == "off":
			pr_en = 0
		pr_save = pr_step(str(got.get("prsave", "")), PR_SAVES, 0)
		pr_quit = pr_step(str(got.get("prquit", "")), PR_QUITS, 15)
	plog("handicap %s, difficulty %s (title.cfg, then %s)%s" % [_hc_text() if lv_hc_on else "off",
		DF_NAMES[lv_df] if lv_df_on else "off",
		ProjectSettings.globalize_path(settings_path) if not got.is_empty() else "nothing saved",
		(", co-op play " + CO_NAMES[co]) if co_on else ""])
	if pr_on:
		plog("practice: %s (ball save %d s, auto quit %d s)" % ["On" if pr_en == 1 else "Off", pr_save, pr_quit])


# -> "saved to <path>" or "NOT saved (<why>)"; written to a temp file, then renamed over the old one
func save_levels() -> String:
	var text := "# PAD custom mode settings, changed on the machine (PAD-2130)\n"
	if lv_hc_on:
		for p in HC_PLAYERS:
			text += "hcap%d = %d\n" % [p + 1, lv_hc[p]]
	if lv_df_on:
		text += "difficulty = %s\n" % DF_KEYS[lv_df]
	if co_on:
		text += "coop = %s\n" % CO_KEYS[co]      # PAD-2137
	if cp_on:
		text += "competition = %s\n" % ("on" if cp else "off")      # PAD-2131
	if ip_on:
		text += "idle_pause = %s\n" % ("on" if ip else "off")      # PAD-2164
	if qh_on:
		text += "quiet_hours = %s\n" % ("on" if qh else "off")      # PAD-2488
	text += cc_settings_text()      # PAD-2489
	for r in settings:
		text += "set.%s = %d\n" % [r["id"], r["idx"]]      # PAD-2367
	text += snd_settings_text()      # PAD-2134
	if th_rows_on():
		text += _cal_theme_text()      # PAD-2497
	text += ac_settings_text()      # PAD-2138
	if sv_on:
		text += "saved_progress = %s\n" % SV_KEYS[sv]      # PAD-2133
	if pr_on:
		text += "practice = %s\nprsave = %d\nprquit = %d\n" % ["on" if pr_en == 1 else "off", pr_save, pr_quit]      # PAD-2132
	var tmp := settings_path + ".tmp"
	var f := FileAccess.open(tmp, FileAccess.WRITE)
	if f == null:
		return "NOT saved (%s)" % error_string(FileAccess.get_open_error())
	f.store_string(text)
	f.close()
	var err := DirAccess.rename_absolute(tmp, settings_path)
	if err != OK:
		return "NOT saved (%s)" % error_string(err)
	return "saved to %s" % ProjectSettings.globalize_path(settings_path)


# PAD-2133: saved progress. The row is on when title.cfg says saved = 1 or a mode keeps a saved variable; then the
# operator's choice (pad_settings.cfg saved_progress, missing = Clear, read in load_levels), the store
# (user://pad_saved.progress) and the boot's check of the row. The game's own factory reset leaves the store alone.
func sv_ready() -> void:
	sv_store = null
	var want := sv_on
	if blocks != null:
		for m in blocks.modes:
			if not m["blocks"]["skey"].is_empty():
				want = true
	if not want or PadBlocks == null:
		sv_on = want and PadBlocks != null
		return
	if not sv_on:                   # a mode keeps one, title.cfg does not say: the operator's choice, read now
		sv_on = true
		sv = 1
		if FileAccess.file_exists(settings_path):
			var got := parse(FileAccess.get_file_as_string(settings_path))
			if str(got.get("saved_progress", "")) in SV_KEYS:
				sv = SV_KEYS.find(str(got["saved_progress"]))
	sv_store = PadBlocks.saved_store(plog)
	sv_store.load_file(SV_FILE)
	if blocks != null:
		blocks.store = sv_store
	sv_check("boot")


# The Saved Progress row read Clear: the store emptied, the row Keep again (saved in pad_settings.cfg).
func sv_check(when: String) -> void:
	if sv_store == null or sv != 1:
		return
	sv_store.clear("SAVED PROGRESS read Clear")
	sv = 0
	var got := save_levels()
	if not got.begins_with("saved"):
		plog("settings: %s" % got)
	plog("saved progress: cleared (SAVED PROGRESS read Clear, %s); the row is Keep again" % when)


# PAD-2131: power on ends a competition: a saved On is written back Off (after the sounds and Saved Progress are read,
# so their lines are kept)
func cp_boot() -> void:
	if not cp_on:
		return
	if not cp_was:
		plog("competition: power on - the row is Off")
		return
	cp_was = false
	cp = 0
	var got := save_levels()
	if got.begins_with("saved"):
		plog("competition: power on - row was On, now Off")
	else:
		plog("competition: power on - row was On, FAIL - %s" % got)


# PAD-2131: Prolonged Competition as it is now, for this game (before co-op's)
func cp_game_start() -> void:
	cp_game = cp if cp_on else 0
	if cp_on:
		plog("competition: game start - " + ("On: no handicap, no co-op, the draws seeded at each ball" if cp_game
			else "Off: a standard game"))


# PAD-2131: a competition game's ball: Godot's random and our own draws seeded from the ball number alone. The Barrels of
# Fun games make draws of their own from generators we have no hand on, so there only ours are even (PAD-2357)
func cp_ball(ball: int) -> void:
	if not cp_game:
		return
	var s := CP_SEED + maxi(0, ball)
	seed(s)
	pad_rng.seed = s
	if host == "gdtoons":
		plog("competition: ball %d - the game's random draws reseeded (seed %d)" % [ball, s])
	else:
		plog("competition: ball %d - our modes' random draws reseeded (seed %d); the game's own are not evened" % [ball, s])


# ---- PAD-2489: captions. title.cfg captions = on [<whole or by_word>] [<size>] [<place>] [<color>] [<background>] puts a Captions row (Off,
# On; Off by default) and the rows of its look on the page (mkjjpmodes.py CAPTIONS_ROW, CAPTION_PARTS). captions.cfg has a
# line a recording, "<path>\t<ms>[,<when each word is said, ms>...]\t<words>", the path in lower case. On, the words of what the game's voice channel plays
# are on the screen while it plays; two lines at a time, longer words a page after the other.
const CC_ID := -93      # the page's row ids: this, and the five below it for the look
const CC_PARTS := [      # key, label, the values shown, title.cfg's words for them, the one a plain "on" means
	["capwords", "Caption Word by Word", ["Off", "On"], ["whole", "by_word"], 1],
	["capsize", "Caption Size", ["Small", "Medium", "Large", "Extra Large"], ["small", "medium", "large", "extra_large"], 1],
	["capplace", "Caption Place", ["Bottom", "Top"], ["bottom", "top"], 0],
	["capcolor", "Caption Color", ["White", "Yellow", "Cyan", "Green"], ["white", "yellow", "cyan", "green"], 0],
	["capback", "Caption Background", ["None", "See-through", "Solid"], ["outline", "see_through", "solid"], 1]]
const CC_SIZES := [[36, 43], [44, 52], [60, 71], [76, 90]]      # the letters and the step to the next line, 768 high
const CC_RGB := ["ffffff", "ffe62e", "4de8ff", "66f266"]
const CC_ALPHA := [0.0, 0.72, 1.0]
const CC_QUIET := 150      # ms the voice has stopped for: its words go
var cc_on := false
var cc := 0
var cc_look := [1, 1, 0, 0, 1]      # word by word, size, place, color, background
var cc_lines := {}      # path -> [ms, words, when each word is said]
var cc_now := {}        # {stream, words, ms, due, t0, seen, pages, look}
var cc_last := [null, 0.0]      # the voice channel's stream and how far in it was
var cc_layer: CanvasLayer = null
var cc_label: Label = null


# title.cfg's value -> [word by word, size, place, color, background] as indices, or [] when it asks for none
static func cc_parse(v: String) -> Array:
	var w := v.strip_edges().to_lower().replace("\t", " ").split(" ", false)
	if w.is_empty() or not w[0] in ["on", "yes"]:
		return []
	var out := []
	for p in CC_PARTS:
		out.append(p[4])
	var had := []
	for x in w.slice(1):
		var at := -1
		for i in CC_PARTS.size():
			if x in CC_PARTS[i][3]:
				at = i
		if at < 0 or at in had:
			return []
		had.append(at)
		out[at] = CC_PARTS[at][3].find(x)
	return out


# PAD-2578: when each of *words* is said, in ms, from "<ms>,<t>,<t>..."; [] when that is not known: they show whole
static func cc_times(field: String, words: String) -> Array:
	var w := field.split(",")
	if w.size() - 1 != words.split(" ", false).size():
		return []
	var out := []
	for t in w.slice(1):
		if not t.is_valid_int() or t.to_int() < 0 or (not out.is_empty() and t.to_int() < out[-1]):
			return []
		out.append(t.to_int())
	return out


static func cc_read(text: String) -> Dictionary:
	var out := {}
	for l in text.split("\n", false):
		var w := l.trim_suffix("\r").split("\t")
		if w.size() == 3 and w[0] != "" and w[1].get_slice(",", 0).is_valid_int() and w[2].strip_edges() != "":
			out[w[0]] = [w[1].get_slice(",", 0).to_int(), w[2].strip_edges(), cc_times(w[1], w[2])]
	return out


func cc_load(title: Dictionary) -> void:
	var got := cc_parse(str(title.get("captions", "")))
	var file := dir.path_join("captions.cfg")
	cc_lines = cc_read(FileAccess.get_file_as_string(file)) if not got.is_empty() and FileAccess.file_exists(file) else {}
	cc_on = not cc_lines.is_empty()
	cc = 0
	cc_now = {}
	if not cc_on:
		return
	cc_look = got
	if FileAccess.file_exists(settings_path):
		var kept := parse(FileAccess.get_file_as_string(settings_path))
		cc = 1 if str(kept.get("captions", "")).strip_edges().to_lower() == "on" else 0
		for i in CC_PARTS.size():
			var at: int = CC_PARTS[i][3].find(str(kept.get(CC_PARTS[i][0], "")).strip_edges().to_lower())
			if at >= 0:
				cc_look[i] = at
	plog("captions: the row is %s, %d callouts have words, %s" % [QH_NAMES[cc], cc_lines.size(), cc_look_text()])


func cc_look_text() -> String:
	var out := PackedStringArray()
	for i in CC_PARTS.size():
		out.append(CC_PARTS[i][3][cc_look[i]])
	return " ".join(out)


func cc_settings_text() -> String:
	if not cc_on:
		return ""
	var out := "captions = %s\n" % ("on" if cc else "off")
	for i in CC_PARTS.size():
		out += "%s = %s\n" % [CC_PARTS[i][0], CC_PARTS[i][3][cc_look[i]]]
	return out


func cc_rows() -> Array:
	if not cc_on:
		return []
	var rows := [["Captions", QH_NAMES.duplicate(), cc, CC_ID]]
	for i in CC_PARTS.size():
		rows.append([CC_PARTS[i][1], CC_PARTS[i][2].duplicate(), cc_look[i], CC_ID - 1 - i])
	return rows


func cc_put(part: int, i: int) -> void:
	if part == 0:
		cc = i
	else:
		cc_look[part - 1] = i


# [ms, words, times] of the game's sound at *path* (res://...), or []: the end of the path is a line's; a project that keeps the
# game's imported files (Looney Tunes) names one <file>-<md5 of its path>
func cc_find(path: String) -> Array:
	var p := path.trim_prefix("res://").to_lower()
	while p != "":
		if cc_lines.has(p):
			return cc_lines[p]
		var cut := p.find("/")
		p = p.substr(cut + 1) if cut >= 0 else ""
	for ext in [".ogg", ".wav", ".mp3"]:
		var k: String = "audio/%s-%s%s" % [path.get_file().to_lower(), path.md5_text(), ext]
		if cc_lines.has(k):
			return cc_lines[k]
	return []


# *words* on lines no wider than *wide*, two a page: [[text, the ms it is over, its words]]: over as the next page's
# first word is said, or with no times (*due*) at its share of the letters
static func cc_pages(words: String, ms: int, f: Font, size: int, wide: float, due: Array = []) -> Array:
	var lines := PackedStringArray()
	var cur := ""
	for w in words.split(" ", false):
		var t: String = cur + " " + w if cur != "" else w
		if cur != "" and f.get_string_size(t, HORIZONTAL_ALIGNMENT_LEFT, -1, size).x > wide:
			lines.append(cur)
			cur = w
		else:
			cur = t
	lines.append(cur)
	var total := 0
	for l in lines:
		total += l.length()
	var out := []
	var done := 0
	var said := 0
	for i in range(0, lines.size(), 2):
		var pg := lines.slice(i, i + 2)
		var n := 0
		for l in pg:
			done += l.length()
			n += l.split(" ", false).size()
		said += n
		var end: int = ms * done / maxi(1, total)
		if not due.is_empty():
			end = due[said] if said < due.size() else ms
		out.append(["\n".join(pg), end, n])
	return out


# how many of *text*'s letters its first *n* words are
static func cc_cut(text: String, n: int) -> int:
	if n <= 0:
		return 0
	for i in text.length():
		if text[i] in [" ", "\n"]:
			n -= 1
			if n == 0:
				return i
	return -1


func cc_tick() -> void:
	var vp = _Audio.voice_player
	var now := Time.get_ticks_msec()
	var plays: bool = vp != null and vp.playing and vp.stream != null
	if cc == 0:
		cc_now = {}
	elif plays:
		var pos: float = vp.get_playback_position()
		if vp.stream != cc_last[0] or pos < cc_last[1] - 0.05:
			var got := cc_find(vp.stream.resource_path)
			cc_now = {}
			if not got.is_empty():
				cc_now = {"words": got[1], "ms": got[0], "due": got[2], "t0": now, "seen": now, "pages": [], "look": []}
				plog("captions: %s" % got[1])
		cc_last = [vp.stream, pos]
		if not cc_now.is_empty():
			cc_now["seen"] = now
	if not plays or cc == 0:
		cc_last = [null, 0.0]
	if not cc_now.is_empty() and (now - cc_now["seen"] > CC_QUIET or now - cc_now["t0"] > cc_now["ms"] + CC_QUIET):
		cc_now = {}
	cc_draw(now)


func cc_draw(now: int) -> void:
	if cc_now.is_empty() or page_open:
		if cc_layer != null:
			cc_layer.visible = false
		return
	if cc_layer == null:
		cc_layer = CanvasLayer.new()
		cc_layer.name = "PadCaptions"
		cc_layer.layer = 129      # over the modes' panel
		cc_label = Label.new()
		cc_label.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
		cc_label.vertical_alignment = VERTICAL_ALIGNMENT_CENTER
		cc_label.visible_characters_behavior = TextServer.VC_CHARS_AFTER_SHAPING      # the words to come keep their place
		cc_layer.add_child(cc_label)
		get_tree().root.add_child(cc_layer)
	var view := get_viewport().get_visible_rect().size
	if view.y > view.x * 0.7:      # Dune: a second screen's picture under the main one
		view.y = view.x * 9.0 / 16.0
	if view.x > view.y * 2.0:      # Winchester: a second screen's picture right of it
		view.x = view.y * 16.0 / 9.0
	var f: Font = ThemeDB.fallback_font
	var scale := view.y / 768.0
	var size := maxi(8, int(CC_SIZES[cc_look[1]][0] * scale))
	if cc_now["look"] != cc_look + [view]:
		cc_now["look"] = cc_look + [view]
		cc_now["pages"] = cc_pages(cc_now["words"], cc_now["ms"], f, size, view.x * 0.86, cc_now["due"])
		cc_label.add_theme_font_override("font", f)
		cc_label.add_theme_font_size_override("font_size", size)
		cc_label.add_theme_constant_override("line_spacing", int(CC_SIZES[cc_look[1]][1] * scale - f.get_height(size)))
		cc_label.add_theme_color_override("font_color", Color.html(CC_RGB[cc_look[3]]))
		cc_label.add_theme_color_override("font_outline_color", Color.BLACK)
		cc_label.add_theme_constant_override("outline_size", maxi(2, size / 5) if cc_look[4] == 0 else 0)
		var back := StyleBoxFlat.new()
		back.bg_color = Color(0, 0, 0, CC_ALPHA[cc_look[4]])
		back.set_corner_radius_all(int(8 * scale))
		cc_label.add_theme_stylebox_override("normal", back)
		cc_label.text = ""
	var at: int = now - cc_now["t0"]
	var text := ""
	var before := 0      # the words of the pages gone by
	for p in cc_now["pages"]:
		text = p[0]
		if at < p[1] or p == cc_now["pages"][-1]:
			break
		before += p[2]
	var said := 0
	for t in cc_now["due"]:
		if t <= at:
			said += 1
	if text != cc_label.text:
		cc_label.text = text
		var wide := 0.0
		var lines := text.split("\n")
		for l in lines:
			wide = maxf(wide, f.get_string_size(l, HORIZONTAL_ALIGNMENT_LEFT, -1, size).x)
		cc_label.size = Vector2(wide + 36 * scale, lines.size() * CC_SIZES[cc_look[1]][1] * scale + 16 * scale)
		var y := 24 * scale if cc_look[2] == 1 else view.y - cc_label.size.y - 24 * scale
		cc_label.position = Vector2((view.x - cc_label.size.x) / 2.0, y)
	if cc_now["due"].is_empty():
		cc_label.visible_characters = -1
	else:      # PAD-2578: nothing before the first word, not even the box; then what is said of the page, or all of it
		cc_label.visible_characters = cc_cut(text, said - before) if cc_look[0] == 1 else -1
	cc_layer.visible = cc_now["due"].is_empty() or said > 0


# ---- PAD-2488: quiet hours. title.cfg quiet_hours = on | <start> <end> [<volume>] puts a Quiet Hours row (Off, On; Off
# by default) on the page (mkjjpmodes.py QUIET_ROW, parse_quiet). On, between the two times by the machine's own clock,
# the whole game plays no louder than <volume> (in the units of its own volume setting; half of what it is set to when
# there is none) and its knocker and shaker coils are not fired. The game's setting is never changed: an effect of ours
# at the end of the Master bus turns down what the game sends it, so a volume changed at night is heard in the morning.
const QH_NAMES := ["Off", "On"]
const QH_ID := -92      # the page row id (-91 is the Inactivity Pauses Timers row)
const QH_ROW := "Quiet Hours"
const QH_HELP := "Lower volume at night, no knocker or shaker. Off by default."
const QH_YEAR := 2024      # an earlier year is a clock nobody set: never quiet
const QH_LETS_GO := ["turn_off", "release_hold", "manual_disable", "disable_coil"]      # a coil let go of always is
var qh_on := false
var qh := 0
var qh_times := [0, 0, -1]      # start, end (minutes after midnight), volume (-1: half)
var qh_quiet := false
var qh_seen := 0             # the row at the last look, for the log
var qh_next := 0             # ms (ticks) of the next look
var qh_amp = null            # our effect on the Master bus, once it was quiet
var qh_said := ""            # the volumes last logged
var qh_held := {}            # coil name -> times not fired
var qh_names := {}           # coil number -> "knocker" or "shaker"


# -> [start, end, volume or -1], or [] when off or wrong
static func qh_parse(text: String) -> Array:
	var w := Array(text.strip_edges().to_lower().replace("\t", " ").split(" ", false))
	if w == ["on"] or w == ["yes"]:
		w = ["22:00", "08:00"]
	if w.size() != 2 and w.size() != 3:
		return []
	var out := []
	for x in w.slice(0, 2):
		var t: PackedStringArray = x.split(":")
		if t.size() != 2 or not t[0].is_valid_int() or not t[1].is_valid_int():
			return []
		out.append(t[0].to_int() * 60 + t[1].to_int())
	if w.size() == 3 and not str(w[2]).is_valid_int():
		return []
	out.append(str(w[2]).to_int() if w.size() == 3 else -1)
	return out


# from start up to end (they may pass midnight; the same = never)
static func qh_inside(now: int, start: int, end: int) -> bool:
	return now >= start and now < end if start <= end else now >= start or now < end


static func _qh_clock(m: int) -> String:
	return "%02d:%02d" % [m / 60, m % 60]


func qh_load(title: Dictionary) -> void:
	var got := qh_parse(str(title.get("quiet_hours", "")))
	qh_on = not got.is_empty()
	qh = 0
	if not qh_on:
		return
	qh_times = got
	if FileAccess.file_exists(settings_path):
		if str(parse(FileAccess.get_file_as_string(settings_path)).get("quiet_hours", "")).strip_edges().to_lower() == "on":
			qh = 1
	qh_seen = qh
	plog("quiet hours: the row is %s, %s to %s, volume %s" % [QH_NAMES[qh], _qh_clock(got[0]), _qh_clock(got[1]),
		"half" if got[2] < 0 else str(got[2])])


# the game's own master volume -> [the setting in its units, those units' top], or [] when this game has none we know
func _qh_volume() -> Array:
	var st = get_node_or_null("/root/Settings")
	if st == null or not st.has_method("get_value"):
		return []
	var std = st.get("standard")
	if std is Dictionary and std.has("volume_master"):      # Looney Tunes: 0 to 1, shown as 0 to 20
		return [float(st.get_value(std["volume_master"])) * 20.0, 20.0]
	var au = st.get("audio")
	if au is Dictionary and au.has("volume_master_godot"):      # Barrels of Fun: 0 to 20, louder while it boosts it
		var v := float(st.get_value(au["volume_master_godot"]))
		if _Audio != null and _Audio.get("volume_boosted") == true and _Audio.get("volume_boost_amount") != null:
			v = minf(20.0, v + float(_Audio.get("volume_boost_amount")))
		return [v, 20.0]
	if au is Dictionary and au.has("volume_master_j"):      # Labyrinth: 0 to 16, sent to its FAST amplifier
		return [float(st.get_value(au["volume_master_j"])), 16.0]
	return []


# how loud the game plays at *v* of its volume, 0 to 1, by its own curve
func _qh_gain(v: float, top: float) -> float:
	if v <= 0.0:
		return 0.0
	if top == 16.0:      # Labyrinth's VOL_DICT: three steps of the amplifier's 63 for each of its own, taken as 1 dB each
		return db_to_linear((v - top) * 3.0)
	return v / 20.0 if host == "gdtoons" else lerpf(0.03, 1.0, (maxf(v, 1.0) - 1.0) / 19.0)


func _qh_num(v: float) -> String:
	return str(int(v)) if is_equal_approx(v, roundf(v)) else "%.1f" % v


func qh_tick() -> void:
	var t := Time.get_ticks_msec()
	if t < qh_next and qh == qh_seen:
		return
	qh_next = t + 500      # the game may raise its volume at any time
	var d := Time.get_datetime_dict_from_system()
	var now := int(d["hour"]) * 60 + int(d["minute"])
	var want: bool = qh == 1 and not page_open and int(d["year"]) >= QH_YEAR and qh_inside(now, qh_times[0], qh_times[1])
	if page_open and qh_quiet:
		want = true      # the page shut decides
	else:
		qh_seen = qh
	var vol := _qh_volume()
	var to := 0.0
	if not vol.is_empty():
		to = minf(vol[0], float(qh_times[2]) if qh_times[2] >= 0 else vol[0] / 2.0)
	var said := "%s -> %s" % [_qh_num(vol[0]), _qh_num(to)] if not vol.is_empty() else "of this game not found"
	if want != qh_quiet:
		qh_quiet = want
		if want:
			qh_held = {}
			var held := _qh_coils(true)
			plog("quiet hours: on (%s, volume %s, %s)" % [_qh_clock(now), said, held])
		else:
			_qh_coils(false)
			var n := []
			for k in qh_held:
				n.append("%s %d" % [k, qh_held[k]])
			plog("quiet hours: off (%s, volume %s, not fired: %s)" % [_qh_clock(now),
				_qh_num(vol[0]) if not vol.is_empty() else "as it was", ", ".join(n) if not n.is_empty() else "none"])
	elif want and said != qh_said:
		plog("quiet hours: volume %s" % said)
	qh_said = said
	if not want and qh_amp == null:
		return
	if qh_amp == null:
		qh_amp = AudioEffectAmplify.new()
		AudioServer.add_bus_effect(0, qh_amp)      # the last one: the games name theirs by number
	var g := 1.0
	if want and not vol.is_empty():
		var full := _qh_gain(vol[0], vol[1])
		g = _qh_gain(to, vol[1]) / full if full > 0.0 else 1.0
	qh_amp.volume_db = maxf(-80.0, linear_to_db(g))


# hold the game's knocker and shaker back, or let them go -> what to log
func _qh_coils(quiet: bool) -> String:
	if _Coils == null:
		return "no coils to hold"
	if qh_names.is_empty():
		for w in ["knocker", "shaker"]:
			var c := _const_of(_Coils, w)
			if c >= 0:
				qh_names[c] = w
	if qh_names.is_empty():
		return "this game has no knocker or shaker"
	if not quiet:
		if "_pad_quiet" in _Coils:
			_Coils.set("_pad_quiet", null)
		return ""
	if not coils_hook():
		return "its knocker and shaker cannot be held"
	for c in qh_names:
		if _Coils.has_method("disable_coil"):
			_Coils.disable_coil(c)      # one running as the hour strikes
	_Coils.set("_pad_quiet", self)
	return " and ".join(PackedStringArray(qh_names.values())) + " off"


# Coils asks before it fires one (coils_hook); true = held back
func qh_coil(c) -> bool:
	if not (c is int or c is float) or not qh_names.has(int(c)):
		return false
	var w: String = qh_names[int(c)]
	qh_held[w] = int(qh_held.get(w, 0)) + 1
	if qh_held[w] == 1:
		plog("quiet hours: %s not fired" % w)
	return true


# PAD-2164: inactivity pauses timers
func ip_join() -> void:
	ip_game = _Game.has_method("pause_timers") and _Game.has_method("resume_timers")
	_Hw.sw_active.connect(_ip_switch)
	_Ev.ball_started.connect(func(): ip_last = Time.get_ticks_msec() / 1000.0)
	_Ev.ball_ending.connect(func(): ip_resume("the ball ended"))
	_Ev.game_ended.connect(func(): ip_resume("the game ended"))
	plog("idle_pause: armed (row %s) - %s" % [IP_NAMES[ip], "the game's timers (Game.pause_timers) and ours wait"
		if ip_game else "this game has no pause_timers: only our mode clocks wait"])


func _ip_switch(sw) -> void:
	if not _is_playfield(_Switches.items[sw].name):
		return
	ip_last = Time.get_ticks_msec() / 1000.0
	ip_resume("a switch: " + _Switches.items[sw].name)


func ip_resume(why: String) -> void:
	if not ip_paused:
		return
	ip_paused = false
	if ip_game and _Game.timers_paused:
		_Game.resume_timers()
	plog("idle_pause: timers resume (%s)" % why)


func ip_tick() -> void:
	var now := Time.get_ticks_msec() / 1000.0
	if hb_by != null:      # PAD-2367: a mode holds the ball, so no switch can come
		ip_last = now
		if ip_paused:
			ip_resume("a mode holds the ball")
		return
	if ip_paused:
		if ip == 0 or not playing():
			ip_resume("the row is Off" if ip == 0 else "no ball in play")
		elif ip_game and not _Game.timers_paused:      # the game ran them on by itself: wait again
			_Game.pause_timers()
		return
	if ip == 0 or not playing() or now - ip_last < IP_SECONDS or _balls_in_play() > 1 or _Game.timers_paused:
		return
	if ip_game:
		if now - ip_tried < 1.0:
			return
		_Game.pause_timers()      # it says no in multiball
		if not _Game.timers_paused:
			ip_tried = now
			return
	ip_paused = true
	plog("idle_pause: no switch for %d s - timers paused%s" % [int(IP_SECONDS), "" if ip_game else " (our clocks only)"])


func _sv_game_end() -> void:
	if blocks != null:
		blocks.game_end()


func b_player_up() -> int:
	return _Game.current_player_index + 1 if game_on or ball_live else 0


# The start count for the player up
func _need(m: Dictionary) -> int:
	var b: Dictionary = m.get("base", {})
	var n: int = b.get("start_count", m["start_count"])
	if n <= 1 or m.get("hc_off", false):
		return n
	var l := level_of(_Game.current_player_index)
	return cd_scale(level_scale(n, l[0], l[1], true), cd_ability(_Game.current_player_index), true)


# Scale m's clock, shots to finish and ball saves for the player up, from the values as written
func _levels(m: Dictionary) -> void:
	var b: Dictionary = m.get("base", {})
	if b.is_empty():
		return
	for k in ["seconds", "complete", "ball_save", "mb_save"]:
		m[k] = b[k]
	_levels_row(m, b)
	var c = cd_of(_Game.current_player_index)      # PAD-2496: then the player's character
	if c == null or c[1] == "none":
		return
	if not m.get("hc_off", false):
		m["seconds"] = cd_scale(m["seconds"], c[1])
		m["complete"] = cd_scale(m["complete"], c[1], true)
	if c[1] == "mode_save":
		m["ball_save"] = maxi(CD_SAVE, m["ball_save"])
	plog('"%s": %s (%s): %d s, shots to finish %d, ball save %d s' % [m["name"], c[0], c[1], m["seconds"], m["complete"], m["ball_save"]])


func _levels_row(m: Dictionary, b: Dictionary) -> void:
	if not (lv_hc_on or lv_df_on) or m.get("hc_off", false):
		return
	var p: int = _Game.current_player_index
	var l := level_of(p)
	var h: int = l[0]
	var d: int = l[1]
	m["seconds"] = level_scale(b["seconds"], h, d)
	m["complete"] = level_scale(b["complete"], h, d, true)
	m["ball_save"] = mini(120, level_scale(b["ball_save"], h, d))
	m["mb_save"] = mini(120, level_scale(b["mb_save"], h, d))
	plog('"%s": player %d handicap %+d, difficulty %s: %d s (%d), shots to finish %d (%d), starts %d (%d), ball save %d s (%d), multiball save %d s (%d)' % [
		m["name"], p + 1, h, DF_NAMES[d], m["seconds"], b["seconds"], m["complete"], b["complete"],
		_need(m), b["start_count"], m["ball_save"], b["ball_save"], m["mb_save"], b["mb_save"]])


# [[label, [value texts], index of the value now, player index or -1 for the difficulty]] of the page
func page_rows() -> Array:
	var rows := []
	if lv_hc_on:
		var vals := []
		for x in range(-3, 4):
			vals.append("%+d" % x if x != 0 else "0")
		for p in HC_PLAYERS:
			rows.append(["Player %d Handicap" % (p + 1), vals, lv_hc[p] + 3, p])
	if lv_df_on:
		rows.append(["Custom Mode Difficulty", DF_NAMES.duplicate(), lv_df, -1])
	if co_on:
		rows.append(["Co-op Play", CO_NAMES.duplicate(), co, -2])      # PAD-2137
	if cp_on:
		rows.append([CP_ROW, CP_NAMES.duplicate(), cp, -8])      # PAD-2131: -5 to -7 are practice's
	if ip_on:
		rows.append([IP_ROW, IP_NAMES.duplicate(), ip, IP_ID])      # PAD-2164
	if qh_on:
		rows.append([QH_ROW, QH_NAMES.duplicate(), qh, QH_ID])      # PAD-2488
	rows += cc_rows()      # PAD-2489
	if sv_on:
		rows.append([SV_ROW, SV_NAMES.duplicate(), sv, -3])      # PAD-2133
	if pr_on:      # PAD-2132
		rows.append(["Practice Mode", ["Off", "On"], pr_en, -5])
		rows.append(["Practice Ball Save", pr_secs(PR_SAVES), maxi(0, PR_SAVES.find(pr_save)), -6])
		rows.append(["Practice Auto Quit", pr_secs(PR_QUITS), maxi(0, PR_QUITS.find(pr_quit)), -7])
	rows += set_rows()      # PAD-2367
	rows += ac_rows()      # PAD-2138
	if th_rows_on():
		rows.append(["Theme", th_names.duplicate(), th - 1, TH_ID])      # PAD-2497
	return rows + snd_rows()      # PAD-2134


func page_put(row: Array, i: int) -> void:
	if row[3] >= SET_ID:      # PAD-2367
		settings[row[3] - SET_ID]["idx"] = i
	elif row[3] == AC_CVD_ID or row[3] == AC_SP_ID:      # PAD-2138
		ac_put(row, i)
	elif row[3] == IP_ID:      # PAD-2164: before the music rows, which take -10 and below
		ip = i
	elif row[3] == QH_ID:      # PAD-2488: likewise
		qh = i
	elif row[3] <= CC_ID and row[3] > CC_ID - 6:      # PAD-2489: likewise
		cc_put(CC_ID - row[3], i)
	elif row[3] == TH_ID:      # PAD-2497: likewise
		th_put(i + 1)
	elif row[3] == -4 or row[3] <= -10:      # PAD-2134: MUSIC MODE, LOUDNESS
		snd_put(row, i)
	elif row[3] >= 0:
		lv_hc[row[3]] = i - 3
	elif row[3] == -2:
		co = i
	elif row[3] == -3:
		sv = i
	elif row[3] == -8:      # PAD-2131 (-5 to -7 are practice's)
		cp = i
	elif row[3] == -5:      # PAD-2132
		pr_en = i
	elif row[3] == -6:
		pr_save = PR_SAVES[i]
	elif row[3] == -7:
		pr_quit = PR_QUITS[i]
	else:
		lv_df = i


# The left and right flipper buttons' switch numbers (Looney Tunes: flipper_button_ll, flipper_button_lr), -1 if none
func _flipper_buttons() -> Array:
	var by := {}
	for n in _Switches.items:
		by[str(_Switches.items[n].name).to_lower()] = n
	var out := []
	for side in [["ll", "left"], ["lr", "right"]]:
		var got := -1
		for w in ["flipper_button_" + side[0], "flipper_button_" + side[1], side[1] + "_flipper_button",
				side[1] + "_flipper", "flipper_" + side[1]]:
			if by.has(w):
				got = by[w]
				break
		if got < 0:
			for name in by:
				if "flipper" in name and not ("eos" in name) and not ("up" in name) \
						and (name.begins_with(side[1]) or name.ends_with("_" + side[0]) or name.ends_with(side[1])):
					got = by[name]
					break
		out.append(got)
	return out


func page_setup() -> void:
	var f := _flipper_buttons()
	page_left = f[0]
	page_right = f[1]
	if page_left < 0 or page_right < 0:
		plog("settings page: no flipper buttons found (left %s, right %s); title.cfg's levels only" % [
			_Switches.items[page_left].name if page_left >= 0 else "none",
			_Switches.items[page_right].name if page_right >= 0 else "none"])
		return
	_Hw.sw_active.connect(func(sw): _page_edge(sw, true))
	_Hw.sw_inactive.connect(func(sw): _page_edge(sw, false))
	page_ready = true
	plog("settings page ready: hold %s and %s for %d s in attract" % [_Switches.items[page_left].name,
		_Switches.items[page_right].name, int(PAGE_HOLD)])


# attract: no game in progress, no ball, not the switch test
func _attract() -> bool:
	return not game_on and not ball_live and not _Hw.sw_test_active


func _page_held(n: int) -> bool:
	return page_down.get(n, false)


func _page_edge(sw, on: bool) -> void:
	var n := int(sw)
	if n != page_left and n != page_right:
		return
	if on:
		page_down[n] = true
		if _page_held(page_left) and _page_held(page_right):
			page_chord = true
		return
	page_down[n] = false
	if not page_open:
		return
	page_last = b_now()
	if page_chord or page_opening:      # the hold that opened it, or both together: only once both are up
		if not (_page_held(page_left) or _page_held(page_right)):
			if page_opening:
				page_opening = false
			else:
				page_close("both flippers")
			page_chord = false
		return
	var rows := page_rows()
	if n == page_left:
		page_row = (page_row + 1) % rows.size()
	else:
		var r: Array = rows[page_row]
		page_put(r, (r[2] + 1) % r[1].size())
		var now_r: Array = page_rows()[page_row]
		plog("settings page: %s = %s" % [now_r[0], now_r[1][now_r[2]]])
	page_draw()


func page_tick() -> void:
	var now := b_now()
	if page_open:
		if not _attract():
			page_close("a game started")
		elif now - page_last >= PAGE_IDLE and not (_page_held(page_left) or _page_held(page_right)):
			page_close("%d s with no press" % int(PAGE_IDLE))
		return
	if _page_held(page_left) and _page_held(page_right) and _attract():
		if not page_holding:
			page_holding = true
			page_held_at = now
		elif now - page_held_at >= PAGE_HOLD and not page_rows().is_empty():      # PAD-2367: game types alone have no row
			page_show()
	else:
		page_holding = false


# Barrels of Fun's attract mode has a chooser of its own (Standard Game, Barrel
# Ball, co-operative...): the right flipper held 3 s opens it, and then each
# flipper press picks another kind of game. Both flippers held, and the presses
# that step our lists, would do that behind our picture, and Start would begin
# whatever it landed on. So while a list of ours is open, the game's is put
# away the way it does it itself: its own countdown run out, which is also what
# puts the game back to its standard one.
func chooser_tick() -> void:
	if not (page_open or pr_open or st_new != []) or game_on:
		return
	var delays = get_tree().root.get_node_or_null("Delays")
	if delays == null:
		return
	for k in _Modes.all_modes:
		var md = _Modes.all_modes[k]
		if not (md is Object and is_instance_valid(md) and "menu_active" in md \
				and "menu_time" in md and md.has_method("_menu_loop")):
			continue
		delays.cancel(md.id, "_do_menu")
		if md.menu_active:
			delays.cancel(md.id, "menu_loop")
			md.menu_time = 0
			md._menu_loop()
			plog("the game's own chooser put away: a %s next" % str(_Game.get("play_mode")).to_lower())


func page_show() -> void:
	co_until = 0.0      # PAD-2137: the page over co-op's result
	page_open = true
	page_opening = true
	page_row = 0
	page_last = b_now()
	page_holding = false
	page_flippers_were = _Flippers != null and _Flippers.get("flippers_enabled") == true      # PAD-2156: BoF too
	if page_flippers_were:
		_Flippers.disable()      # the flipper buttons work the page, not the flippers
	plog("settings page: OPEN")
	page_draw()


func page_close(why: String) -> void:
	page_open = false
	page_chord = false
	page_opening = false
	var saved := save_levels()
	plog("settings page: CLOSED (%s), %s: handicap %s, difficulty %s%s" % [why, saved,
		_hc_text() if lv_hc_on else "off", DF_NAMES[lv_df] if lv_df_on else "off",
		(", co-op play " + CO_NAMES[co]) if co_on else ""] + (
		(", prolonged competition " + CP_NAMES[cp]) if cp_on else "") + (      # PAD-2131
		(", inactivity pauses timers " + IP_NAMES[ip]) if ip_on else "") + (      # PAD-2164
		(", quiet hours " + QH_NAMES[qh]) if qh_on else "") + (      # PAD-2488
		(", captions " + QH_NAMES[cc]) if cc_on else "") + (      # PAD-2489
		(", music mode %d (%s)" % [snd_mode, snd["names"][snd_mode - 1]]) if snd_rows_on() else "") + (
		(", theme %d (%s)" % [th, th_names[th - 1]]) if th_rows_on() else ""))      # PAD-2497
	if page_flippers_were:
		_Flippers.enable()
	page_flippers_were = false
	draw()      # a mode's panel again, or none


# Our panel, opaque black (the attract stays under it): the row and its value, then how to work it
func page_draw() -> void:
	var rows := page_rows()
	if rows.is_empty():
		return
	page_row = clampi(page_row, 0, rows.size() - 1)
	var r: Array = rows[page_row]
	var cfg := {"panel_color": "000000"}
	var at := _panel_box(cfg)
	labels["title"].text = "%s  (%d of %d)" % [str(r[0]).to_upper(), page_row + 1, rows.size()]
	labels["value"].text = str(r[1][r[2]])
	labels["timer"].text = "LEFT: NEXT   RIGHT: CHANGE   BOTH: SAVE"   # inside the box, over no game text
	labels["timer"].set_meta("secs", -2)
	_fit(labels["title"])
	_fit(labels["value"])
	_fit(labels["timer"])
	var help: String = settings[r[3] - SET_ID]["help"] if r[3] >= SET_ID else ""      # PAD-2367: a mode's own row says what it does
	_draw_lines(cfg, at[0], at[1], at[2], [[help.to_upper(), 0xffffff]] if help != "" else [])



# ------------------------------------------------------------------ the modes' own rows (PAD-2367)
# A mode's `setting = key | Label | values | default | help` lines (JJP's operator menu rows) are rows of the settings
# page; blocks read them.  Saved as "set.<mode file>.<key> = <place>"; a line of title.cfg is one row all modes share.
const SET_ID := 1000      # a row's id: this and its place in settings
var settings := []


# one line -> its row, or null (mkjjpmodes.parse_setting is the check's)
static func set_parse(line: String):
	var f := []
	for x in line.split("|", true, 4):
		f.append(x.strip_edges())
	if f.size() < 3 or f[0] == "" or f[1] == "" or f[2] == "":
		return null
	var vals := []
	var re := RegEx.create_from_string("^(-?\\d+)\\s*-\\s*(-?\\d+)(?:\\s+by\\s+(\\d+))?$")
	var r := re.search(f[2])
	if r != null:
		var st := maxi(1, r.get_string(3).to_int())
		var v := r.get_string(1).to_int()
		while v <= r.get_string(2).to_int() and vals.size() < 64:
			vals.append(str(v))
			v += st
	else:
		for x in f[2].split(","):
			if x.strip_edges() != "" and vals.size() < 64:
				vals.append(x.strip_edges())
	if vals.is_empty():
		return null
	var at := 0
	for i in range(vals.size()):
		if f.size() > 3 and vals[i].to_lower() == f[3].to_lower():
			at = i
			break
	return {"key": f[0], "label": f[1], "values": vals, "idx": at, "help": f[4] if f.size() > 4 else "", "numeric": r != null}


func set_load(title: Dictionary) -> void:
	settings = []
	var shared := _lines(title, "setting")
	var got := {}
	if all.any(func(m): return str(m["cfg"].get("setting", "")) != "") and FileAccess.file_exists(settings_path):
		got = parse(FileAccess.get_file_as_string(settings_path))
	var by := {}
	for m in all:
		m["settings"] = {}
		for ln in _lines(m["cfg"], "setting"):
			var row = set_parse(ln)
			if row == null:
				plog("%s: setting %s: cannot be read; skipped" % [m["file"], ln])
				continue
			row["id"] = "%s.%s" % ["title" if ln in shared else str(m["file"]).get_basename(), row["key"]]
			if not by.has(row["id"]):
				var v := str(got.get("set." + row["id"], "")).strip_edges()
				if v.is_valid_int() and v.to_int() >= 0 and v.to_int() < row["values"].size():
					row["idx"] = v.to_int()
				by[row["id"]] = row
				settings.append(row)
				plog("setting %s: %s = %s" % [row["id"], row["label"], row["values"][row["idx"]]])
			m["settings"][row["key"]] = by[row["id"]]


func set_rows() -> Array:
	var out := []
	for i in range(settings.size()):
		out.append([settings[i]["label"], settings[i]["values"].duplicate(), settings[i]["idx"], SET_ID + i])
	return out


# what a mode reads: a number row's number, else the choice's place (0: the first)
func b_setting(m: Dictionary, key) -> int:
	var r = m.get("settings", {}).get(key)
	if r == null:
		return 0
	return r["values"][r["idx"]].to_int() if r["numeric"] else r["idx"]


# ------------------------------------------------------------------ wizard modes (PAD-2367)
# start_all and its progress board, JJP's keys (tools/jjp_emu/MODES.md): a game mode counts for the player up when it
# starts with a ball in play, one the game starts with the ball too.  When one ends, and at a ball's start, the board
# shows which are played, as long as no mode of ours and none of the counted ones runs.
var wz_any := false
var wz_running = null      # the game's modes at the last look, [] at a ball's start
var wz_nodes := []         # the board's pictures on the screen
var wz_key := ""


func wz_rules(fn: String, m: Dictionary, cfg: Dictionary) -> void:
	m["all"] = []
	for part in str(cfg.get("start_all", "")).split(","):
		var k := place_key(part)
		if k != "" and not (k in m["all"]):
			m["all"].append(k)
	var n := to_int(cfg.get("start_all_count", "0"))
	m["all_need"] = mini(n, m["all"].size()) if n > 0 else m["all"].size()
	m["all_got"] = {}      # player (or side) -> the modes they played
	m["progress"] = []
	m["prog_pic"] = str(cfg.get("progress_picture", ""))
	var whole := _box(cfg["progress_at"] if str(cfg.get("progress_at", "")) != "" else "0 0 100 100")
	m["prog_at"] = whole
	m["prog_secs"] = maxi(1, to_int(cfg.get("progress_seconds", "5")))
	m["prog_until"] = 0.0
	m["prog_lit"] = ""
	for ln in _lines(cfg, "progress"):
		var w := Array(ln.split(" ", false))
		var at := whole
		if w.size() >= 6 and w.slice(-4).all(func(x): return x.trim_suffix("%").is_valid_float()):
			at = _box(" ".join(PackedStringArray(w.slice(-4))))
			w = w.slice(0, -4)
		if w.size() < 2 or w.size() > 3 or not (place_key(w[0]) in m["all"]):
			plog("%s: progress %s: not <a start_all mode> <picture> [<unlit picture>] [x y w h]; skipped" % [fn, ln])
			continue
		m["progress"].append([place_key(w[0]), w[1], w[2] if w.size() > 2 else "", at])
	if m["all"].is_empty():
		return
	wz_any = true
	plog("mode %s start_all: %d of %s; progress board: %s" % [fn, m["all_need"], " ".join(PackedStringArray(m["all"])),
		("%d picture(s), %d s" % [m["progress"].size() + (1 if m["prog_pic"] != "" else 0), m["prog_secs"]])
		if not m["progress"].is_empty() or m["prog_pic"] != "" else "none"])


# the start_all modes the player up (or their side) has played
func wz_got(m: Dictionary) -> Array:
	return m["all_got"].get(co_side(_Game.current_player_index), [])


func b_all_played(m: Dictionary) -> int:
	return wz_got(m).size()


func wz_look(names_now: Array) -> void:
	var running := []
	for k in names_now:
		running.append(place_key(k))
	var was = wz_running
	wz_running = running
	if was == null:
		return
	for k in was:
		if k in running:
			continue
		for m in all:
			if m["prog_lit"] == k:
				m["prog_lit"] = ""
				wz_show(m, "%s ended" % k)
	var side := co_side(_Game.current_player_index)
	for k in running:
		if k in was:
			continue
		for m in all:
			if not (k in m["all"]) or k in m["all_got"].get(side, []):
				continue
			if not m["all_got"].has(side):
				m["all_got"][side] = []
			m["all_got"][side].append(k)
			plog("%s: %s %d played %s - %d of %d (start_all)" % [m["name"], "side" if co_game != 0 else "player",
				side, k, m["all_got"][side].size(), m["all_need"]])
			if m["progress"].any(func(p): return p[0] == k):
				m["prog_lit"] = k
			wz_check(m)


func wz_check(m: Dictionary) -> void:
	if m["all"].is_empty() or m["running"] or m["pending"] != "" or wz_got(m).size() < m["all_need"]:
		return
	var no := _blocked(m)
	if no != "":
		plog("%s: its start_all modes are played - not started (%s)" % [m["name"], no])
		return
	_earned(m, "%d of its %d start_all modes played" % [wz_got(m).size(), m["all"].size()])


# A ball starts: the board of a player who has some of the modes, and a wizard mode still owed.
func wz_ball() -> void:
	wz_running = []
	for m in all:
		m["prog_lit"] = ""
		m["prog_until"] = 0.0
		if not m["all"].is_empty() and not wz_got(m).is_empty():
			wz_show(m, "ball start")
			wz_check(m)


func wz_show(m: Dictionary, why: String) -> void:
	if (m["progress"].is_empty() and m["prog_pic"] == "") or m["running"]:
		return
	m["prog_until"] = now_ms() / 1000.0 + m["prog_secs"]
	plog("%s: progress board for %d s (%s): %d of %d" % [m["name"], m["prog_secs"], why, wz_got(m).size(), m["all_need"]])


# the mode whose board is on the screen now, or null
func wz_up() -> Variant:
	if not ball_live or all.any(func(m): return m["running"]):
		return null
	for m in all:
		if m["prog_until"] > now_ms() / 1000.0 \
				and not m["all"].any(func(k): return wz_running != null and k in wz_running):
			return m
	return null


# progress_picture, then each mode's lit or unlit picture over it; only when what is up changes
func wz_draw() -> void:
	var m: Variant = wz_up()
	var key := "" if m == null else "%s %s" % [m["file"], wz_got(m)]
	var under := gt_under()      # the game type menu's picture, or a score table's
	if not under.is_empty():
		m = {"name": under[0], "prog_pic": under[1], "prog_at": under[2], "progress": []}
		key = "under " + str(under)
	if key == wz_key:
		return
	wz_key = key
	for n in wz_nodes:
		if is_instance_valid(n):
			n.queue_free()
	wz_nodes = []
	if m == null:
		return
	var want := [[m["prog_pic"], m["prog_at"]]] if m["prog_pic"] != "" else []
	for p in m["progress"]:
		var pic: String = p[1] if p[0] in wz_got(m) else p[2]
		if pic != "":
			want.append([pic, p[3]])
	if media_layer == null:
		media_layer = CanvasLayer.new()
		media_layer.layer = 127                      # under the panel (128), over the game
		add_child(media_layer)
	var size := _screen()
	for x in want:
		var img := Image.load_from_file(dir.path_join(x[0]))
		if img == null:
			plog("%s: progress picture %s could not be read" % [m["name"], x[0]])
			continue
		var tr := TextureRect.new()
		tr.texture = ImageTexture.create_from_image(img)
		tr.expand_mode = TextureRect.EXPAND_IGNORE_SIZE
		tr.stretch_mode = TextureRect.STRETCH_KEEP_ASPECT_CENTERED
		media_layer.add_child(tr)
		_place(tr, x[1], size, Vector2(img.get_width(), img.get_height()))
		wz_nodes.append(tr)


# ------------------------------------------------------------------ practice mode (PAD-2132)
# title.cfg practice = on.  Both flippers held 1.5 s in attract open a menu: NORMAL GAME, then each mode.  A game
# started on a mode is a practice game: each ball plays that mode and is the player's last, the flippers go off when
# the mode is over (or no flipper was pressed for the auto quit time), the score feed posts nothing of it, and 4 s
# after it the menu is back on the same pick.  The Practice Mode, Practice Ball Save and Practice Auto Quit rows are
# on the settings page.  tools/spooky_emu/modes/unity/PadModes.cs (Practice) is the reference.
const PR_SAVES := [0, 5, 10, 15, 20, 25, 30, 35, 40, 45, 50, 55, 60]
const PR_QUITS := [0, 5, 10, 15, 20, 25, 30, 35, 40, 45, 50, 55, 60, 65, 70, 75, 80, 85, 90, 95, 100, 105, 110, 115, 120]
const PR_HOLD := 1.5
const PR_END_QUIET := 1.5
const PR_START_WAIT := 5.0
const PR_AGAIN_AFTER := 4.0
var pr_on := false          # title.cfg practice = on
var pr_en := 1              # the Practice Mode row: 0 Off, 1 On
var pr_save := 0
var pr_quit := 15
var pr_game = null          # the practice game's pick (a mode), kept until the menu is back
var pr_again = null
var pr_again_at := -1.0
var pr_open := false
var pr_opening := false
var pr_chord := false
var pr_l := false
var pr_r := false
var pr_menu: PrMenu = null  # PAD-2372: its lines
var pr_title := {}          # title.cfg
var pr_idle := 30.0         # title.cfg practice_count
var pr_left := 0            # the seconds left it shows
var pr_armed = null         # the pick when the game's start closed the menu before its message came
var pr_held_at := -1.0
var pr_last := 0.0
var pr_ball_at := -1.0
var pr_flip_at := 0.0       # the last flipper press (or the ball's start)
var pr_end_at := -1.0
var pr_own_at := -1.0       # PAD-2747: when the game's own mode had its start
var pr_started := false
var pr_flip_off := false
var pr_balls_old := -1


# PAD-2372: the practice menu laid out as title.cfg's practice_row lines say: folders, order, names, what is left off.
# pinball_decryptor/core/practice_layout.py is the reference; tools/jjp_emu/padlayout.h is the same walk in C.
class PrMenu:
	const DEEP := 4
	const KINDS := ["folder", "mode", "type", "game", "games"]
	var rows := []
	var cands := []
	var items := []
	var opened := -1
	var sel := 0
	var normal := "NORMAL GAME"
	var heading := "PRACTICE"

	# "<depth> [hide] <folder|mode|type|game|games> [id] [| name]"
	func add_row(v: String) -> bool:
		var bar := v.find("|")
		var words := Array((v if bar < 0 else v.substr(0, bar)).replace("\t", " ").split(" ", false))
		if rows.size() >= 128 or words.size() < 2 or not (words[0] in ["0", "1", "2", "3", "4"]):
			return false
		var r := {"depth": str(words.pop_front()).to_int(), "hide": false, "name": "" if bar < 0 else v.substr(bar + 1).strip_edges().left(31)}
		if str(words[0]).to_lower() == "hide":
			r["hide"] = true
			words.pop_front()
		if words.is_empty() or not (str(words[0]).to_lower() in KINDS):
			return false
		r["kind"] = str(words.pop_front()).to_lower()
		r["id"] = " ".join(PackedStringArray(words))
		if r["id"] == "" and r["kind"] != "folder" and r["kind"] != "games":
			return false
		rows.append(r)
		return true

	func clear() -> void:
		cands = []
		items = []
		opened = -1
		sel = 0

	func offer(kind: String, what, id: String, label: String) -> void:
		cands.append({"kind": kind, "ref": what, "id": id, "label": label, "used": false})

	func _item(c: Dictionary, label: String, parent: int) -> Dictionary:
		c["used"] = true
		return {"kind": c["kind"], "ref": c["ref"], "label": label, "parent": parent, "shown": true}

	func build() -> void:
		var found := {}
		for n in rows.size():      # a mode a row names is that row's, whatever a group says
			for c in cands:
				if not c["used"] and c["kind"] == rows[n]["kind"] and str(c["id"]).to_lower() == str(rows[n]["id"]).to_lower():
					c["used"] = true
					found[n] = c
					break
		var got := []
		var at := {}
		var can := 0
		for n in rows.size():
			var r: Dictionary = rows[n]
			if r["hide"]:
				if r["kind"] == "games":
					for c in cands:
						if c["kind"] == "game":
							c["used"] = true
				continue
			if r["kind"] != "folder" and r["kind"] != "games" and not found.has(n):
				continue      # its mode is not on this machine
			var depth: int = mini(r["depth"], can)
			var parent: int = at[depth - 1] if depth > 0 else -1
			can = depth
			if r["kind"] == "folder":
				at[depth] = got.size()
				can = mini(depth + 1, DEEP)
				got.append({"kind": "folder", "ref": null, "label": r["name"] if r["name"] != "" else "FOLDER", "parent": parent, "shown": false})
			elif r["kind"] == "games":
				for c in cands:
					if c["kind"] == "game" and not c["used"]:
						got.append(_item(c, c["label"], parent))
			else:
				got.append(_item(found[n], r["name"] if r["name"] != "" else found[n]["label"], parent))
		for c in cands:
			if not c["used"]:
				got.append(_item(c, c["label"], -1))
		for n in range(got.size() - 1, -1, -1):
			if got[n]["shown"] and got[n]["parent"] >= 0:
				got[got[n]["parent"]]["shown"] = true
		var place := {}
		items = []
		for n in got.size():
			if got[n]["shown"]:
				place[n] = items.size()
				got[n]["parent"] = place.get(got[n]["parent"], -1)
				items.append(got[n])
		opened = -1
		sel = 0

	func page() -> Array:
		return range(items.size()).filter(func(n): return items[n]["parent"] == opened)

	func here():
		var p := page()
		return items[p[sel - 1]] if sel > 0 and sel <= p.size() else null

	func count() -> int:      # the page's lines, the normal game's (or BACK) with them
		return page().size() + 1

	func folders() -> bool:
		return items.any(func(i): return i["kind"] == "folder")

	func title() -> String:
		return heading if opened < 0 else str(items[opened]["label"])

	func label(line: int) -> String:
		var p := page()
		if line <= 0 or line > p.size():
			return normal if opened < 0 else "< BACK"
		var i: Dictionary = items[p[line - 1]]
		return str(i["label"]) + (" >" if i["kind"] == "folder" else "")

	func move(step: int) -> void:
		sel = posmod(sel + step, count())

	func both() -> void:      # both flippers: into a folder, or back out of one
		var h = here()
		if h != null and h["kind"] == "folder":
			opened = page()[sel - 1]
			sel = 1
		elif opened >= 0:
			var was := opened
			opened = items[opened]["parent"]
			sel = page().find(was) + 1

	func chosen():      # the line Start plays: {kind, ref}, or null for a normal game
		var h = here()
		return h if h != null and h["kind"] != "folder" else null

	func plays() -> int:      # the lines that start something, on every page
		return items.filter(func(i): return i["kind"] != "folder").size()

	func pick():      # what Start plays, or null for a normal game
		var h = here()
		return h["ref"] if h != null and h["kind"] != "folder" else null

	func go_to(what, kind := "") -> void:
		opened = -1
		sel = 0
		for n in items.size():
			if items[n]["kind"] != "folder" and (kind == "" or items[n]["kind"] == kind) and is_same(items[n]["ref"], what):
				opened = items[n]["parent"]
				sel = page().find(n) + 1
				return


static func pr_step(v: String, steps: Array, def: int) -> int:
	var w := v.strip_edges()
	if w.is_valid_int() and steps.has(w.to_int()):
		return w.to_int()
	return def


func pr_secs(steps: Array) -> Array:
	var out := []
	for x in steps:
		out.append("Off" if x == 0 else "%d s" % x)
	return out


func pr_active() -> bool:
	return pr_on and pr_en == 1 and page_ready


func pr_label(m: Dictionary) -> String:
	var t := str(m.get("title", "")).strip_edges()
	return (t if t != "" else str(m["name"])).to_upper()


func pr_name() -> String:
	return pr_menu.label(pr_menu.sel)


# the menu's lines: a normal game, the game types (PAD-2367), then practice on each mode, laid out as title.cfg says
func pr_lay_out() -> void:
	var types := not gt_open().is_empty()
	if pr_menu == null:
		pr_menu = PrMenu.new()
		if types:
			pr_menu.heading = gt_text("game_type_title", "GAME TYPE")
			pr_menu.normal = gt_text("game_type_normal", "NORMAL GAME")
		var words := str(pr_title.get("practice_title", "")).strip_edges()
		if words != "":
			pr_menu.heading = words
		words = str(pr_title.get("practice_normal", "")).strip_edges()
		if words != "":
			pr_menu.normal = words
		for row in str(pr_title.get("practice_row", "")).split("\n", false):
			if not pr_menu.add_row(row):
				plog("title.cfg: practice_row = %s: not used" % row)
		words = str(pr_title.get("practice_count", "")).strip_edges()
		if words.is_valid_int():
			pr_idle = clampf(words.to_int(), 10, 120)
	pr_menu.clear()
	for m in gt_open():
		var called := str(m["cfg"]["game_type"]).strip_edges()
		pr_menu.offer("type", m, called, called)
	if pr_active():
		for m in all:
			pr_menu.offer("mode", m, str(m["file"]).get_basename(), ("PRACTICE: " if types else "") + pr_label(m))
		if own != null:      # PAD-2747: the game's own, but one a mode of ours is named after
			var ours := all.map(func(x): return pr_label(x))
			for m in own.all:
				if not pr_label(m) in ours:
					pr_menu.offer("game", m, m["name"], ("PRACTICE: " if types else "") + pr_label(m))
	pr_menu.build()


# once a frame, after the settings page
func pr_tick() -> void:
	var now := b_now()
	var l := page_ready and _page_held(page_left)
	var r := page_ready and _page_held(page_right)
	var l_edge := l != pr_l
	var r_edge := r != pr_r
	pr_l = l
	pr_r = r
	if pr_game != null and game_on:
		pr_play(now, l_edge or r_edge)
		return
	if gt_over and game_on:      # PAD-2367
		pr_play(now, true)
		return
	if not pr_active() and gt_open().is_empty():
		if pr_open:
			pr_close("Practice Mode is Off")
		return
	if st_new != []:      # PAD-2367: the flippers pick a player's initials
		pr_held_at = -1.0
		return
	if page_open or game_on or ball_live or video != null:
		if pr_open:
			if game_on:
				pr_armed = pr_menu.chosen()
			pr_close("the settings page opened" if page_open else "a game started")
		pr_held_at = -1.0
		return
	if pr_again_at > 0.0 and now >= pr_again_at:
		pr_again_at = -1.0
		pr_game = null
		pr_show(pr_again, "the practice game is over - Start plays it again")
		return
	if not pr_open:
		if l and r and _attract():
			if pr_held_at < 0.0:
				pr_held_at = now
			elif now - pr_held_at >= PR_HOLD:
				pr_held_at = -1.0
				pr_opening = true
				pr_show(null, "both flippers held")
		else:
			pr_held_at = -1.0
		return
	if l and r:
		pr_chord = true
	if l_edge or r_edge:
		pr_last = now
	if (l_edge and not l) or (r_edge and not r):      # a release
		if pr_chord or pr_opening:
			if not l and not r:
				var folder: bool = not pr_opening and pr_menu.folders()      # both let go: into a folder, or back out
				pr_opening = false
				pr_chord = false
				if folder:
					pr_menu.both()
					plog("practice: both flippers: %s, on %s" % [pr_menu.title(), pr_name()])
					pr_draw()
		else:
			pr_menu.move(1 if r_edge and not r else -1)
			plog("practice: " + pr_name())
			pr_draw()
	if now - pr_last >= pr_idle and not l and not r:
		pr_menu.sel = 0
		pr_close("%d s with no press" % int(pr_idle))
	elif pr_secs_left() != pr_left:
		pr_draw()


func pr_secs_left() -> int:
	return maxi(0, ceili(pr_idle - (b_now() - pr_last)))


func pr_show(on, why: String) -> void:
	pr_lay_out()
	if on != null:
		pr_menu.go_to(on, "game" if on.has("own") else "mode")
	pr_armed = null
	pr_open = true
	pr_last = b_now()
	var games: int = pr_menu.items.filter(func(i): return i["kind"] == "game").size()
	plog("practice: menu OPEN (%s), %d of ours, %d of the game's: %s" % [why, pr_menu.plays() - games, games, pr_name()])
	pr_draw()


func pr_close(why: String) -> void:
	pr_open = false
	pr_chord = false
	pr_opening = false
	plog("practice: menu closed (%s)" % why)
	draw()      # a mode's panel again, or none


# The settings page's labels: the title, the line, the hint
func pr_draw() -> void:
	var cfg := {"panel_color": "000000"} if gt_items.is_empty() else gt_look
	var at := _panel_box(cfg)
	labels["title"].text = "%s  (%d of %d)" % [pr_menu.title(), pr_menu.sel + 1, pr_menu.count()]
	labels["value"].text = pr_name()
	pr_left = pr_secs_left()
	var hint := "FLIPPERS: CHOOSE%s   START: PLAY" % ("   BOTH: OPEN" if pr_menu.folders() else "")
	if not gt_items.is_empty():
		hint = gt_text("game_type_hint", hint if pr_menu.folders() else "FLIPPERS TO CHOOSE - START TO PLAY")
	labels["timer"].text = "" if hint.to_lower() == "none" else "%s   %d" % [hint, pr_left]
	labels["timer"].set_meta("secs", -2)
	_fit(labels["title"])
	_fit(labels["value"])
	_fit(labels["timer"])
	_draw_lines(cfg, at[0], at[1], at[2], [])


# the game's start: a practice game when the menu was on a mode
func pr_game_start() -> void:
	pr_again_at = -1.0
	pr_game = null
	pr_flip_off = false
	pr_started = false
	pr_ball_at = -1.0
	pr_end_at = -1.0
	pr_balls_old = -1
	gt_game = null
	gt_over = false
	st_best = {}
	st_game_start()
	var pick = pr_menu.chosen() if pr_open else pr_armed
	pr_armed = null
	pr_own_at = -1.0
	if pick != null and pick["kind"] in ["mode", "game"] and pr_active():
		pr_game = pick["ref"]
		if pr_game.has("own"):
			pr_game["running"] = false
	elif pick != null and pick["kind"] == "type":      # PAD-2367
		gt_game = pick["ref"]
		gt_over = gt_game["cfg"].get("game_over", "no").strip_edges().to_lower() == "yes"
		plog("game type: \"%s\" picked%s" % [str(gt_game["cfg"]["game_type"]).strip_edges(), " - each player has one ball at it" if gt_over else ""])
	if pr_open:
		pr_close("a practice game" if pr_game != null else "a normal game" if gt_game == null else "a game type")
	if pr_game != null:
		plog("practice: \"%s\" picked - a practice game (ball save %d s, auto quit %d s)" % [pr_label(pr_game), pr_save, pr_quit])


func pr_ball_start() -> void:
	if gt_game != null and not gt_over:      # PAD-2367: the game type's mode starts on each player's first ball
		if _Game.ball == 1 and not (int(_Game.current_player_index) in gt_had) and not gt_game["running"]:
			gt_had.append(int(_Game.current_player_index))
			_start(gt_game)
		return
	var plays = gt_game if gt_over else pr_game
	if plays == null:
		return
	if gt_over:
		gt_no_extra()
	pr_ball_at = b_now()
	pr_flip_at = pr_ball_at
	pr_end_at = -1.0
	pr_started = false
	if pr_balls_old < 0:
		pr_balls_old = _Game.balls_per_game
	_Game.balls_per_game = _Game.ball
	plog("practice: the player's last ball (ball %s of %s)" % [_Game.ball, _Game.balls_per_game])
	if plays.has("own"):      # PAD-2747: once the ball is on the playfield (pr_own_play)
		pr_own_at = -1.0
		plays["running"] = false
	elif not plays["running"]:
		_start(plays)
	if pr_save > 0 and pr_game != null:
		_save(pr_game, pr_save)


# PAD-2747: a mode of the game's own, the way the game starts it -> whether it has had its start
func pr_own_play(m: Dictionary, now: float) -> bool:
	if pr_own_at < 0.0:
		var in_lane: bool = own.lane(m) if not valid_seen else false
		if not own.running(m):
			if not valid_seen and now - pr_ball_at < own.LANE:
				pr_flip_at = now      # the ball waits in the lane: the auto quit has not begun
				return false
			plog("practice: %s of the game's own is started (%s)" % [m["name"], "the ball is on the playfield" if valid_seen else "%d s in the lane" % int(own.LANE)])
			own.start(m)
		elif not in_lane and not valid_seen:
			return false
		else:
			plog("practice: %s of the game's own is started (the game did it on the plunge)" % m["name"])
		pr_own_at = now
		pr_flip_at = now
	var on: bool = own.running(m)
	if on != m["running"]:
		m["running"] = on
		plog("practice: %s of the game's own %s" % [m["name"], "RUNS" if on else "ENDED"])
	if not on and not pr_started:
		pr_flip_at = now      # its intro plays: the auto quit has not begun
	return true


func pr_play(now: float, edge: bool) -> void:
	if edge:
		pr_flip_at = now
	var plays = gt_game if gt_over else pr_game
	if plays.has("own"):
		own.unstick(plays, now)      # also once the ball is ending
	if pr_ball_at < 0.0:
		return
	if pr_flip_off:
		if plays.has("own") and _Flippers != null and _Flippers.get("flippers_enabled") == true:      # the game's mode had them put on again
			_Flippers.disable()
		if plays.has("own"):      # PAD-2747: a mode of the game's that saves every ball would never end
			pr_save_off()
		return
	var owns: bool = plays.has("own")
	if owns and not pr_own_play(plays, now):
		return
	if plays["running"]:
		pr_started = true
		if owns:
			pr_end_at = -1.0      # one in two parts: the next one began
	if pr_end_at < 0.0 and ((pr_started and not plays["running"]) or (not pr_started
			and (now - pr_own_at >= own.WAIT if owns else now - pr_ball_at >= PR_START_WAIT))):
		pr_end_at = now
		plog("practice: %s %s - the flippers go off in %s s" % [pr_label(plays), "is over" if pr_started else "did not start", PR_END_QUIET])
	var why := ""
	if pr_end_at > 0.0 and now - pr_end_at >= PR_END_QUIET:
		why = "the mode is over"
	elif pr_game != null and pr_quit > 0 and now - pr_flip_at >= pr_quit:
		why = "no flipper for %d s" % pr_quit
	if why == "":
		return
	pr_flip_off = true
	if _Flippers != null:
		_Flippers.disable()
	if gt_over:      # PAD-2367: nothing brings the ball back, and no more balls are owed
		gt_no_extra()
	if gt_over or owns:
		pr_save_off()
	plog("practice: %s - the flippers are off, the ball drains" % why)


func pr_save_off() -> void:
	var t = _trough()
	if t != null and t.get("ball_save_active") == true and t.has_method("disable_ball_save"):
		t.disable_ball_save()


func pr_ball_end() -> void:
	pr_ball_at = -1.0
	if not pr_flip_off:
		return
	pr_flip_off = false
	if _Flippers != null:
		_Flippers.enable()


# after the feed's game end (it posts nothing while pr_game is set)
func pr_game_end() -> void:
	if pr_game == null and not gt_over:
		gt_game = null
		return
	pr_ball_end()
	if pr_balls_old >= 0:
		_Game.balls_per_game = pr_balls_old
		pr_balls_old = -1
	if gt_over:      # PAD-2367
		plog("game type: \"%s\" is over" % gt_game["name"])
		gt_game = null
		gt_over = false
		return
	plog("practice: the practice game is over (not posted)")
	pr_again = pr_game
	pr_again_at = b_now() + PR_AGAIN_AFTER


# ------------------------------------------------------------------ game types and their score tables (PAD-2367)
# A mode with a game_type line is a line of its own on the menu practice mode uses (both flippers held in attract).  A
# game started on it starts the mode on each player's first ball; with game_over = yes that ball is the player's last, as
# in a practice game, but its scores count.  score_table keeps the best mode totals of those games in a file beside the
# settings, takes a new place's initials after the game, and shows the table in attract.  A mode with a score_table and
# no game_type keeps the best runs of every game but a practice game (PAD-2491).
const GT_MAX := 9
const ST_IDLE := 20.0       # no press for this long: the initials are taken as they are
const ST_FIRST := 15.0      # the first table, this long into attract, and at most this long between two tables
const ST_REPEAT := 0.6      # a flipper held this long runs through the letters
const ST_LETTERS := "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 <"      # < takes the last letter back
var gt_items := []          # the modes with a game_type, in file order
var gt_title := {}          # title.cfg
var gt_look := {}           # the menu's panel
var gt_pics := false
var gt_game = null          # this game's game type
var gt_over := false        # and it ends with the mode
var gt_had := []            # the players whose first ball started it
var st_tables := []         # [{m, places, rows: [[total, initials]], path, every, secs, next, lit}], best first
var st_best := {}           # [mode file, player] -> best total this game
var st_new := []            # places made and not entered yet, by player: [{p, at: [[table, total, place]]}]
var st_gap := 0.0           # no other table before this
var st_typed := ""
var st_at := 0              # the letter being picked
var st_last := 0.0
var st_l := -1.0            # since when each flipper is down (-1: up)
var st_r := -1.0
var st_both := false
var st_step := 0.0
var st_drawn := ""
var st_cur = null           # the table on the screen
var st_lit := -1
var st_until := 0.0
var st_in := false          # in attract


func gt_text(key: String, stock: String) -> String:
	var v := str(gt_title.get(key, "")).strip_edges()
	return v if v != "" else stock


# after the modes are read
func gt_load(title: Dictionary) -> void:
	gt_title = title
	gt_items = []
	st_tables = []
	gt_pics = false
	for m in all:
		var cfg: Dictionary = m["cfg"]
		if str(cfg.get("game_type", "")).strip_edges() != "":
			if gt_items.size() >= GT_MAX:
				continue
			gt_items.append(m)
		var places := clampi(str(cfg.get("score_table", "0")).to_int(), 0, 10)
		if places <= 0:
			continue
		var every := str(cfg.get("score_table_every", "45")).to_int()
		var secs := str(cfg.get("score_table_seconds", "8")).to_int()
		var t := {"m": m, "places": places, "rows": [], "every": maxi(5, every), "secs": maxi(2, secs), "next": 0.0, "lit": -1,
			"path": settings_path.get_base_dir().path_join("pad_scores_%s.txt" % str(m["file"]).get_basename())}
		if FileAccess.file_exists(t["path"]):
			t["rows"] = st_parse(FileAccess.get_file_as_string(t["path"]), places)
		gt_pics = gt_pics or str(cfg.get("score_table_picture", "")) != ""
		st_tables.append(t)
	if gt_items.is_empty():
		if not st_tables.is_empty():
			plog("score tables: %d, of the modes' best runs in any game" % st_tables.size())
		return
	gt_pics = gt_pics or str(title.get("game_type_picture", "")) != ""
	gt_look = {"panel_color": gt_text("game_type_panel_color", "000000e0"), "panel_at": title.get("game_type_at", ""),
		"title_color": gt_text("game_type_title_color", "ffdc00"), "value_color": gt_text("game_type_pick_color", "ffffff"),
		"timer_color": gt_text("game_type_hint_color", "c8c8c8"), "font_title": title.get("game_type_font_title", ""),
		"font_value": title.get("game_type_font_item", ""), "font_timer": title.get("game_type_font_hint", ""),
		"title_at": title.get("game_type_title_at", ""), "value_at": title.get("game_type_lines_at", ""),
		"timer_at": title.get("game_type_hint_at", "")}
	plog("game types: %d on the menu, %d with a score table" % [gt_items.size(), st_tables.size()])


# no extra ball is played in a challenge game
func gt_no_extra() -> void:
	var p = _Game.current_player
	if p != null and int(p.data.get("extra_balls_pending", 0)) > 0:
		p.data["extra_balls_pending"] = 0


# the picture that goes under the menu or a score table -> [name, file, box], or []
func gt_under() -> Array:
	if st_cur != null:
		var cfg: Dictionary = st_cur["m"]["cfg"]
		var pic := str(cfg.get("score_table_picture", "")).strip_edges()
		if pic != "":
			return [st_cur["m"]["name"], pic, _box(cfg.get("score_table_picture_at", "0 0 100 100"))]
	elif pr_open and not gt_items.is_empty() and gt_text("game_type_picture", "") != "":
		return ["the game type menu", gt_text("game_type_picture", ""), _box(gt_text("game_type_picture_at", "0 0 100 100"))]
	return []


# "<total> <initials>" a line -> [[total, initials]], best first
static func st_parse(text: String, places: int) -> Array:
	var out := []
	for raw in text.split("\n"):
		var s := raw.strip_edges()
		var sp := s.find(" ")
		var n := s if sp < 0 else s.substr(0, sp)
		if n.is_valid_int() and n.to_int() > 0:
			st_put(out, n.to_int(), "" if sp < 0 else s.substr(sp + 1).strip_edges().left(3), places)
	return out


# a total into the rows; the older of two equal ones stays above -> its place from 0, or -1
static func st_put(rows: Array, total: int, who: Variant, places: int) -> int:
	var i := 0
	while i < rows.size() and rows[i][0] >= total:
		i += 1
	if total <= 0 or i >= places:
		return -1
	rows.insert(i, [total, who])
	if rows.size() > places:
		rows.resize(places)
	return i


func st_save(t: Dictionary) -> void:
	var text: String = "# PAD score table of %s: a total and its initials a line, best first\n" % t["m"]["name"]
	for r in t["rows"]:
		text += "%d %s\n" % [r[0], r[1]]
	var tmp: String = t["path"] + ".tmp"
	var f := FileAccess.open(tmp, FileAccess.WRITE)
	if f == null:
		plog("score table: NOT saved (%s)" % error_string(FileAccess.get_open_error()))
		return
	f.store_string(text)
	f.close()
	var err := DirAccess.rename_absolute(tmp, t["path"])
	plog("score table: %s" % ("saved to " + ProjectSettings.globalize_path(t["path"]) if err == OK
			else "NOT saved (%s)" % error_string(err)))


# whether a run of the mode counts for its table in this game: a game type's in its own game only (PAD-2491)
func st_counts(m: Dictionary) -> bool:
	if str(m["cfg"].get("game_type", "")).strip_edges() != "":
		return gt_game != null and is_same(m, gt_game)
	return pr_game == null and str(m["cfg"].get("score_table", "0")).to_int() > 0


# a run of a mode ended
func st_ran(m: Dictionary) -> void:
	if st_counts(m):
		var k := [str(m["file"]), int(m.get("run_player", 0))]
		st_best[k] = maxi(int(st_best.get(k, 0)), int(m["total"]))


func st_game_start() -> void:
	while st_new != []:      # Start was pressed before the initials were in: kept as they are
		st_enter("a new game started")
	for t in st_tables:
		t["lit"] = -1
	st_hide()
	gt_had = []


# the places left once all the players' totals are in; a player is asked for the initials once, for all of them
func st_game_end() -> void:
	var by := {}
	var keys: Array = st_best.keys()
	keys.sort()
	for t in st_tables:
		var rows: Array = t["rows"].duplicate(true)
		var mine := keys.filter(func(k): return k[0] == str(t["m"]["file"]))
		for k in mine:
			st_put(rows, st_best[k], k, t["places"])
		for k in mine:
			var i := -1
			for n in rows.size():
				if rows[n][1] is Array and rows[n][1][1] == k[1]:
					i = n
			plog("score table: player %d's %d %s" % [k[1] + 1, st_best[k],
				"makes place %d of \"%s\"" % [i + 1, t["m"]["name"]] if i >= 0 else "makes no place of \"%s\"" % t["m"]["name"]])
			if i >= 0:
				if not by.has(k[1]):
					by[k[1]] = []
				by[k[1]].append([t, st_best[k], i])
	var who: Array = by.keys()
	who.sort()
	for p in who:
		var best := 0      # the player's best place leads: the page shows it
		for n in by[p].size():
			if by[p][n][2] < by[p][best][2]:
				best = n
		by[p].push_front(by[p].pop_at(best))
		st_new.append({"p": p, "at": by[p]})
	st_best = {}
	st_begin()


func st_begin() -> void:
	st_typed = ""
	st_at = 0
	st_drawn = ""
	st_l = -1.0
	st_r = -1.0
	st_both = false
	st_last = b_now()


# the first player's places go into their tables, as typed so far
func st_enter(why: String) -> void:
	var x: Dictionary = st_new.pop_front()
	var name3 := st_typed.strip_edges() if st_typed.strip_edges() != "" else "---"
	for y in x["at"]:
		var t: Dictionary = y[0]
		var i := st_put(t["rows"], y[1], name3, t["places"])
		if i >= 0:
			t["lit"] = i
			plog("score table: player %d's %d entered as \"%s\": place %d of \"%s\" (%s)" % [x["p"] + 1, y[1], name3, i + 1, t["m"]["name"], why])
			st_save(t)
	st_begin()
	if st_new == []:
		st_show_lit()


# the next table with a new place, once, with that place lit -> whether there was one
func st_show_lit() -> bool:
	for t in st_tables:
		if t["lit"] >= 0:
			var i: int = t["lit"]
			t["lit"] = -1
			st_show(t, i)
			return true
	return false


func st_up() -> bool:
	return st_new != [] or st_cur != null or st_tables.any(func(t): return t["lit"] >= 0)


func st_show(t: Dictionary, lit: int) -> void:
	if t["rows"] == []:
		return
	st_cur = t
	st_lit = lit
	st_until = b_now() + t["secs"]
	plog("score table: \"%s\" shown (%d places)" % [t["m"]["name"], t["rows"].size()])
	st_draw()


func st_hide() -> void:
	if st_cur == null:
		return
	st_cur["next"] = b_now() + st_cur["every"]
	st_gap = b_now() + minf(ST_FIRST, st_cur["every"])      # the game's own attract, between two
	st_cur = null
	if lines_label != null:
		lines_label.visible = false
	draw()


# once a frame
func st_tick() -> void:
	var now := b_now()
	var free: bool = _attract() and not page_open and not pr_open and co_until <= 0.0 and video == null
	if not free:
		if st_cur != null:
			st_hide()
		st_in = st_in and _attract()
		st_drawn = ""
		st_last = now
		return
	if not st_in:
		st_in = true
		for t in st_tables:
			t["next"] = now + ST_FIRST
	if st_new != []:
		if at_cur >= 0:
			at_stop("a player's initials")
		st_pick(now)
		return
	if st_cur != null:
		if now >= st_until:
			st_hide()
		return
	if st_tables.any(func(t): return t["lit"] >= 0):
		if at_cur >= 0:
			at_stop("a score table with a new place")
		st_show_lit()
		return
	if at_cur >= 0 or attract_plain() or now < st_gap:
		return
	var due = null      # the one that has waited longest
	for t in st_tables:
		if now >= t["next"] and (due == null or t["next"] < due["next"]):
			due = t
	if due != null:
		due["next"] = now + due["every"]
		st_show(due, -1)


# title.cfg attract_champions = off: a table shows only when a place was just made
func attract_plain() -> bool:
	return gt_text("attract_champions", "on").to_lower() in ["off", "no"]


# the initials: left and right flipper step through the letters, both together take one
func st_pick(now: float) -> void:
	if not page_ready:
		st_enter("no flipper buttons")
		return
	var l := _page_held(page_left)
	var r := _page_held(page_right)
	var step := 0
	if l and r:
		st_both = true
	if l and st_l < 0.0 or r and st_r < 0.0:
		st_last = now
		st_step = now + ST_REPEAT
	elif not st_both and l != r and now >= st_step:
		st_step = now + 0.12
		st_last = now
		step = 1 if r else -1
	if not l and not r and (st_l >= 0.0 or st_r >= 0.0):
		if st_both:
			st_both = false
			st_take()
			if st_new == [] or st_drawn == "":
				return
		elif now - maxf(st_l, st_r) < ST_REPEAT:
			step = 1 if st_r >= 0.0 else -1
	st_l = (st_l if st_l >= 0.0 else now) if l else -1.0
	st_r = (st_r if st_r >= 0.0 else now) if r else -1.0
	if step != 0:
		st_at = posmod(st_at + step, ST_LETTERS.length())
	if now - st_last >= ST_IDLE:
		st_enter("%d s with no press" % int(ST_IDLE))
		return
	st_pick_draw()


func st_take() -> void:
	var c := ST_LETTERS[st_at]
	if c == "<":
		st_typed = st_typed.left(-1) if st_typed != "" else ""
	else:
		st_typed += c
	if st_typed.length() >= 3:
		st_enter("all three letters")


func st_pick_draw() -> void:
	var p: int = st_new[0]["p"]
	var x: Array = st_new[0]["at"][0]
	var c := ST_LETTERS[st_at]
	var key := "%s|%s|%s" % [p, st_typed, c]
	if key == st_drawn:
		return
	st_drawn = key
	var m: Dictionary = x[0]["m"]
	var cfg: Dictionary = m["cfg"].duplicate()
	for k in ["panel_at", "title_at", "value_at", "timer_at"]:
		cfg.erase(k)
	cfg["panel"] = "middle"
	var at := _panel_box(cfg)
	var out := []
	for i in 3:
		out.append(st_typed[i] if i < st_typed.length() else "[%s]" % ("_" if c == " " else c) if i == st_typed.length() else "-")
	labels["title"].text = "PLAYER %d - PLACE %d" % [p + 1, x[2] + 1]
	labels["value"].text = "  ".join(PackedStringArray(out))
	labels["timer"].text = "FLIPPERS: CHOOSE   BOTH: TAKE IT"
	labels["timer"].set_meta("secs", -2)
	for k in labels:
		_fit(labels[k])
	_draw_lines(cfg, at[0], at[1], at[2], [])


# the table: its heading in the top fifth of its panel, a row a place under it
func st_draw() -> void:
	var cfg: Dictionary = st_cur["m"]["cfg"]
	var tint := str(cfg.get("score_table_title_color", cfg.get("title_color", "ffffff")))
	var line := str(cfg.get("score_table_line_color", cfg.get("value_color", "ffdc00")))
	var view := _screen()
	var where := str(cfg.get("score_table_at", "")).strip_edges()
	if where == "":
		where = "20 8 60 84"
	var look := {"panel_at": where, "panel_color": cfg.get("score_table_panel_color", "000000c8"),
		"title_at": "4 3 92 14", "title_color": tint, "font_title": cfg.get("score_table_font_title", cfg.get("font_title", "")),
		"font_value": cfg.get("score_table_font_line", cfg.get("font_value", ""))}
	var at := _panel_box(look)
	var h: float = at[2]
	var w: float = at[1]
	labels["title"].text = str(cfg.get("score_table_title", "")).strip_edges() if str(cfg.get("score_table_title", "")).strip_edges() != "" \
			else st_cur["m"]["name"].to_upper() + " HIGH SCORES"
	labels["value"].text = ""
	labels["timer"].text = ""
	labels["timer"].set_meta("secs", -2)
	_fit(labels["title"])
	_draw_lines(look, at[0], w, h, [["", 0]])
	var row: float = h * 0.76 / st_cur["places"]
	var size := int(minf(minf(row * 0.68, h * 0.12), w * 0.055))
	lines_label.position = Vector2(box.position.x + w * 0.05, box.position.y + h * 0.20)
	lines_label.size = Vector2(w * 0.90, h * 0.78)
	lines_label.add_theme_font_size_override("normal_font_size", size)
	lines_label.add_theme_constant_override("table_h_separation", int(w * 0.04))
	lines_label.add_theme_constant_override("table_v_separation", 0)
	var out := ""
	for i in st_cur["rows"].size():
		var r: Array = st_cur["rows"][i]
		var col := colour(line)
		if i == st_lit:
			col = Color.WHITE if col != Color.WHITE else Color("ffdc00")
		var hex := col.to_html(false)
		out += "[cell expand=1][color=#%s]%d.[/color][/cell][cell expand=2][color=#%s]%s[/color][/cell][cell expand=5][right][color=#%s]%s[/color][/right][/cell]" % [
			hex, i + 1, hex, str(r[1]).replace("[", "[lb]"), hex, commas(r[0])]
	lines_label.text = "[table=3]" + out + "[/table]"


# ------------------------------------------------------------------ the game's scoring
func _score() -> int:
	return _Game.current_player.data.score if _Game.current_player != null else 0


func _award(points: int) -> int:
	if points > 0 and cd_ability(_Game.current_player_index) == "double_points":      # PAD-2496
		points *= 2
	var before := _score()
	_Game.score(points)
	return _score() - before


# ------------------------------------------------------------------ the game's sounds
func _sound(m: Dictionary, key: String, which: String = "") -> void:
	var name: String = which if which != "" else m["by_now"].get(key, m["cfg"].get(key, ""))
	if name != "" and _is_file(name):
		_sound_file(m, key, name)
		return
	if name == "":
		return
	if mx_own_way(m, key, name):      # PAD-2367: that channel of the game's is down: ours plays beside it
		return
	if _Audio.voice_lines.has(name):
		_voice_poll()
		var busy = _Audio.active_voice_key if _Audio.voice_player != null and _Audio.voice_player.playing else null
		_Audio.play_voice(name, _play_queued())
		plog("%s: %s %s (%s) to the game's voice channel%s" % [m["name"], key, name, _Audio.voice_lines[name],
			"" if busy == null else ", queued behind %s" % busy])
		voices.append([name, Time.get_ticks_msec(), voice_starts + 1 if busy != null else 0])
		_watch_voices()
	elif _Audio.sfx.has(name):
		_Audio.play_sfx(name)
		plog("%s: %s %s queued as a sound effect (Audio.play_sfx)" % [m["name"], key, name])
	else:
		plog("%s: %s %s: no such sound in this game" % [m["name"], key, name])


# ------------------------------------------------------------------ the ball and the game's sound (PAD-2367)
# game_sounds: the channels a mode refuses are taken down over MX_FADE seconds and then muted on the game's own buses, so
# a game waiting for a callout to end still sees it end.  music_duck: these games dip their music with compressors on the
# music bus, driven by the voice and effect buses; while a mode asks for another depth those are off and our own level at
# the end of that bus follows the callouts.
const MX_FADE := 0.3
const MX_BUSES := {"voice": "speech", "topper": "speech", "sfx": "fx", "heavy_sfx": "fx"}
var mx_down := {}          # bus -> [seconds its fade has run, its volume before]
var mx_gain = null         # our level on the music bus, once one was needed
var mx_level := 1.0
var mx_low := 1.0
var mx_ducking := false
var mx_voices := []        # our own players on the speech channel
var hud_at := []           # title.cfg hud_at: where the game keeps its score, x y w h in % of the screen


# game_sounds: null = all, else the channels heard. These games play fanfares as effects, so both words are one channel.
static func mx_heard(v: String) -> Variant:
	var w := _words(v.to_lower())
	if w.is_empty() or "all" in w:
		return null
	var out := []
	if "speech" in w:
		out.append("speech")
	if "fx" in w or "fanfare" in w:
		out.append("fx")
	return out


# music_duck: -1 the game's own dip, else the share of the music kept under a callout
static func mx_share(v: String) -> float:
	var s := v.strip_edges().to_lower()
	if s == "light":
		return 0.708
	if s == "none":
		return 1.0
	return clampf(int(s) / 100.0, 0.0, 1.0) if s.is_valid_int() else -1.0


# the running mode that started last and asks for something of its own; null = the game's own ways
func mx_asked(key: String, stock) -> Variant:
	var best = null
	for m in all:
		if m["running"] and not m["carried"] and m[key] != stock and (best == null or m["started_at"] >= best["started_at"]):
			best = m
	return best


func mx_refused(kind: String) -> bool:
	var m = mx_asked("mx_heard", null)
	return m != null and not (kind in m["mx_heard"])


# The bus one of ours plays on: the game's, or while that one is down one of our own at the same level
func mx_bus(bus: String) -> String:
	if not (MX_BUSES.has(bus) and mx_refused(MX_BUSES[bus])):
		return bus
	var ours := "pad_" + bus
	var i := AudioServer.get_bus_index(ours)
	if i < 0:
		AudioServer.add_bus()
		i = AudioServer.bus_count - 1
		AudioServer.set_bus_name(i, ours)
	var g := AudioServer.get_bus_index(bus)
	AudioServer.set_bus_send(i, AudioServer.get_bus_send(g))
	AudioServer.set_bus_volume_db(i, mx_down[bus][1] if mx_down.has(bus) else AudioServer.get_bus_volume_db(g))
	return ours


# A sound of the game's that the mode itself plays, while the game's channel for it is down: true when played here
func mx_own_way(m: Dictionary, key: String, name: String) -> bool:
	var speech: bool = _Audio.voice_lines.has(name)
	if not (speech or _Audio.sfx.has(name)) or not mx_refused("speech" if speech else "fx"):
		return false
	var st = _Audio.voice_lines[name] if speech else _Audio.sfx[name]
	if st is String or st is StringName:
		st = load(str(st))
	if not st is AudioStream:
		plog("%s: %s %s: not a sound that can play beside the game's (%s)" % [m["name"], key, name, st])
		return false
	var p := AudioStreamPlayer.new()
	p.stream = st
	p.bus = mx_bus("voice" if speech else "sfx")
	add_child(p)
	p.finished.connect(p.queue_free)
	p.play()
	if speech:
		mx_voices.append(p)
	plog("%s: %s %s played beside the game's own (game_sounds)" % [m["name"], key, name])
	return true


func mx_talking() -> bool:
	var keep := []
	for p in mx_voices:
		if is_instance_valid(p) and p.playing:
			keep.append(p)
	mx_voices = keep
	if not keep.is_empty():
		return true
	if mx_refused("speech"):
		return false
	for n in ["voice_player", "topper_player"]:
		var p = _Audio.get(n)
		if p != null and p is AudioStreamPlayer and p.playing:
			return true
	return false


func mx_tick(delta: float) -> void:
	for bus in MX_BUSES:
		var i := AudioServer.get_bus_index(bus)
		if i < 0:
			continue
		if mx_refused(MX_BUSES[bus]):
			if not mx_down.has(bus):
				mx_down[bus] = [0.0, AudioServer.get_bus_volume_db(i)]
				plog("the game's %s sounds are down (game_sounds)" % bus)
			var d: Array = mx_down[bus]
			d[0] += delta
			if d[0] < MX_FADE:
				AudioServer.set_bus_volume_db(i, d[1] + linear_to_db(maxf(0.001, 1.0 - d[0] / MX_FADE)))
			elif not AudioServer.is_bus_mute(i):
				AudioServer.set_bus_mute(i, true)
				AudioServer.set_bus_volume_db(i, d[1])
		elif mx_down.has(bus):
			AudioServer.set_bus_volume_db(i, mx_down[bus][1])
			AudioServer.set_bus_mute(i, false)
			mx_down.erase(bus)
			plog("the game's %s sounds are back" % bus)
	mx_duck_tick(delta)


func mx_duck_tick(delta: float) -> void:
	var m = mx_asked("mx_duck", -1.0)
	var bus := AudioServer.get_bus_index("music")
	if bus < 0 or (m == null and not mx_ducking):
		return
	if (m != null) != mx_ducking:
		mx_ducking = m != null
		if mx_ducking:
			mx_low = 1.0
			plog("%s: %d%% of the music is kept under a callout (music_duck)" % [m["name"], roundi(m["mx_duck"] * 100)])
		else:
			plog("the game's own dip under callouts is back (the music went down to %d%%)" % roundi(mx_low * 100))
		for i in AudioServer.get_bus_effect_count(bus):
			var e = AudioServer.get_bus_effect(bus, i)
			if e is AudioEffectCompressor and str(e.sidechain) != "":
				AudioServer.set_bus_effect_enabled(bus, i, not mx_ducking)
	if mx_gain == null:
		mx_gain = AudioEffectAmplify.new()
		AudioServer.add_bus_effect(bus, mx_gain)
	var want: float = m["mx_duck"] if m != null and mx_talking() else 1.0
	mx_level = move_toward(mx_level, want, delta / (0.15 if want < mx_level else 0.5))
	mx_low = minf(mx_low, mx_level)
	mx_gain.volume_db = linear_to_db(maxf(0.0001, mx_level))


# hud: "x y w h" -> [x, y, w, h], or [] when there is none
static func hud_parse(v: String) -> Array:
	var out := []
	for x in v.split(" ", false):
		if x.is_valid_float():
			out.append(float(x))
	return out if out.size() == 4 and out[2] > 0 and out[3] > 0 else []


# The biggest part of the screen beside the score's strip, x y w h in %
static func hud_free(at: Array) -> Array:
	var best := [0.0, 0.0, 100.0, 100.0]
	var most := -1.0
	for r in [[0.0, 0.0, 100.0, at[1]], [0.0, at[1] + at[3], 100.0, 100.0 - at[1] - at[3]],
			[0.0, 0.0, at[0], 100.0], [at[0] + at[2], 0.0, 100.0 - at[0] - at[2], 100.0]]:
		if r[2] > 0 and r[3] > 0 and r[2] * r[3] > most:
			most = r[2] * r[3]
			best = r
	return best


# auto_launch: while a multiball mode runs, a ball that lies half a second in the shooter lane is launched, whatever put
# it there: again after AL_AGAIN seconds, and only every AL_SLOW once four tries did not move it.
const AL_REST := 0.5
const AL_AGAIN := 2.5
const AL_SLOW := 10.0
var al_since := 0.0
var al_next := 0.0
var al_tries := 0
var al_was = null          # the game's own auto_launch_allowed, while a mode with auto_launch = no holds it


func al_lane() -> int:
	var t = _trough()
	var n = t.get("shooter_switch") if t != null else null
	if n is int and n >= 0:
		return n
	for w in ["shooter_lane", "shooter", "plunger_lane"]:
		var i := find_switch(w)
		if i >= 0:
			return i
	return -1


func al_closed(n: int) -> bool:
	if _Switches.has_method("is_active"):
		return bool(_Switches.is_active(n))
	var st = _switch_states()
	return st is Array and n < st.size() and int(st[n]) == 1


func al_coil() -> int:
	var c: Dictionary = own_consts(_Coils)
	for w in ["AUTOPLUNGER", "AUTO_PLUNGER", "AUTOLAUNCH", "AUTO_LAUNCH", "PLUNGER", "LAUNCH"]:
		if c.has(w) and c[w] is int:
			return c[w]
	for k in c:
		var n := str(k).to_lower()
		if c[k] is int and ("plunge" in n or "launch" in n):
			return c[k]
	return -1


# PAD-2743: the ball a mode's ball save gave back is the player's to launch: from the save until it has left the lane
# (or 15 s with no ball seen there)
var save_hand_at := 0.0
var save_hand_in := false


func b_save_hand() -> void:
	save_hand_at = b_now()
	save_hand_in = false
	al_tick()


func save_hand_tick() -> bool:
	if save_hand_at <= 0.0:
		return false
	if not playing():
		save_hand_at = 0.0
		return false
	var lane := al_lane()
	var there := lane >= 0 and al_closed(lane)
	if there and not save_hand_in:
		save_hand_in = true
		plog("ball save: the ball waits in the lane for the player")
	elif not there and (save_hand_in or b_now() - save_hand_at > 15.0):
		plog("ball save: " + ("the player launched it" if save_hand_in else "no ball was seen in the lane"))
		save_hand_at = 0.0
	return save_hand_at > 0.0


# PAD-2743: balls that wait for the player.  Looney Tunes' trough counts the balls it launches itself: that count is kept
# at 0, and its own Launch button does the rest.  A trough with neither that nor auto_launch_allowed is stopped at its
# launch coil, which fires for a second after the launch button.  A press the game does not answer launches the ball here.
var al_gate := false
var al_gate_bad := false
var al_count := false      # the trough's count is the one held
var al_kick := false       # our own launch goes through
var al_press := -10.0
var al_down := false


func al_button() -> int:
	for w in ["launch", "launch_button", "action_button", "action"]:
		var i := find_switch(w)
		if i >= 0:
			return i
	return -1


func al_fire(t) -> String:
	var how := ""
	al_kick = true
	if t != null and t.has_method("actually_launch"):
		t.actually_launch()
		how = "trough.actually_launch"
	elif al_coil() >= 0:
		_coil_pulse(al_coil(), 0)
		how = "coil %d" % al_coil()
	al_kick = false
	return how


func al_by_hand(on: bool, t, flag: bool) -> void:
	var counts: bool = t != null and not flag and t.get("num_balls_to_autoplunge") is int and t.has_method("set_num_to_autoplunge")
	if counts and on and t.num_balls_to_autoplunge > 0:
		t.set_num_to_autoplunge(0, "PAD: THE PLAYER LAUNCHES")
	if counts and on != al_count:
		al_count = on
		plog("the balls wait for the plunge" if on else "the game launches its balls itself again")
	var gate := on and not flag and not counts and not al_gate_bad
	if gate != al_gate:
		if hb_by == null and video == null and not vm_hook_coils(self if gate else null):
			al_gate_bad = true
			gate = false
		al_gate = gate
		if gate:
			plog("the balls wait for the plunge: the launch coil is held")
	var n := al_button() if on else -1
	var down := n >= 0 and al_closed(n)
	if down and not al_down:
		al_press = b_now()
	al_down = down
	if on and al_press > 0.0 and b_now() - al_press > 0.5:
		al_press = -10.0
		var lane := al_lane()
		if lane >= 0 and al_closed(lane) and hb_by == null:
			plog("the player's press launches the ball in the shooter lane (%s)" % al_fire(t))


func al_tick() -> void:
	var by = null
	var no = false
	for m in all:
		if m["running"] and m["launch"]:
			by = m
		no = no or (m["running"] and m["no_launch"])
	no = save_hand_tick() or no                     # PAD-2743
	if by == null and gt_over and pr_flip_off:      # a challenge game that is over: a ball in the lane goes too, to drain
		by = gt_game
	var t = _trough()
	var flag: bool = t != null and t.get("auto_launch_allowed") is bool
	al_by_hand(no and by == null, t, flag)
	if flag and (no and by == null) != (al_was != null):
		if al_was == null:
			al_was = t.auto_launch_allowed
			t.auto_launch_allowed = false
			plog("the balls wait for the plunge (%s)" % ("a ball save block" if save_hand_at > 0.0 else "auto_launch = no"))
		else:
			t.auto_launch_allowed = al_was
			al_was = null
	if by == null or not playing() or hb_by != null:
		al_since = 0.0
		return
	var lane := al_lane()
	if lane < 0:
		return
	var now := now_ms() / 1000.0
	if not al_closed(lane):
		if al_tries > 0 and al_since > 0.0:
			plog("%s: the ball left the shooter lane" % by["name"])
		al_since = 0.0
		al_tries = 0
		return
	if al_since == 0.0:
		al_since = now
		al_next = now + AL_REST
	if now < al_next:
		return
	al_tries += 1
	al_next = now + (AL_AGAIN if al_tries < 4 else AL_SLOW)
	var how := al_fire(t)
	if how == "":
		if al_tries == 1:
			plog("%s: auto_launch: this game's launch coil was not found" % by["name"])
		return
	if al_tries <= 4:
		plog("%s: a ball in the shooter lane launched (%s, try %d)" % [by["name"], how, al_tries])


# hold_ball: every eject the game asks for is kept, the last one per coil, and sent when the ball is let go: by the mode,
# at its end, or after HB_MAX seconds.  The flippers, slingshots, bumpers and what only makes a noise or a light work on.
const HB_MAX := 60.0
const HB_PASS := ["flip", "sling", "pop", "bumper", "shaker", "knocker", "bell", "motor", "light", "lamp", "flash", "gi",
	"led", "topper"]
const HB_FIRES := [0x84, 0x85, 0x94, 0x95, 0xA6, 0x81, 0xBA, 0xBB, 0xBF]
var hb_by = null           # the mode holding the balls
var hb_at := 0.0
var hb_kept := {}          # coil -> the call (Barrels of Fun) or the message (Looney Tunes), in the order asked for
var hb_names := {}         # coil -> its name in the game's Coils


func hb_passes(c: int) -> bool:
	if hb_names.is_empty():
		var consts: Dictionary = own_consts(_Coils)
		for k in consts:
			if consts[k] is int:
				hb_names[consts[k]] = str(k).to_lower()
	var n: String = hb_names.get(c, "")
	for w in HB_PASS:
		if (w == "gi" and n == "gi") or (w != "gi" and w in n):
			return true
	return c == al_coil()      # the launch button is dead meanwhile: its shot is not kept either


func hb_hold(m: Dictionary) -> void:
	if hb_by != null or video != null:
		return
	if host == "cooper" and not vm_hook_coils(self):
		plog("%s: hold_ball: this game's coil calls cannot be held" % m["name"])
		return
	hb_by = m
	hb_at = now_ms() / 1000.0
	hb_kept = {}
	plog("%s: every ball is held: the game's ejects wait (hold_ball)" % m["name"])


# Barrels of Fun: Coils asks before each call (vm_hook_coils); true = held back
func coil_ask(what: String, args: Array) -> bool:
	if args.is_empty():
		return false
	var c := int(args[0])
	if al_gate and not al_kick and c == al_coil() and b_now() - al_press > 1.0 \
			and not what in ["turn_off", "release_hold", "manual_disable", "disable_coil"]:
		return true                # PAD-2743: it waits for the player
	if hb_by == null or host != "cooper":
		return false
	if what in ["turn_off", "release_hold", "manual_disable", "disable_coil"]:
		if hb_kept.has(c) and hb_kept[c][0] in ["turn_on", "hold", "endless_hold"]:
			hb_kept.erase(c)      # the game let go of it itself
		return false
	if c == al_coil():
		return true
	if hb_passes(c):
		return false
	hb_kept.erase(c)
	hb_kept[c] = [what, args]
	return true


func hb_tick() -> void:
	if not playing():
		hb_release("the ball is over")
		return
	if now_ms() / 1000.0 - hb_at > HB_MAX:
		hb_release("%d s is the longest" % int(HB_MAX))
		return
	if host == "cooper":
		return
	var keep := []
	var al := al_coil()
	for msg in _Hw.outbound_message_queue:
		var fires: bool = msg is Array and msg.size() >= 3 and int(msg[0]) == _Hw.TX and (int(msg[1]) in HB_FIRES \
			or (int(msg[1]) == 0x83 and msg.size() >= 4 and int(msg[3]) != 0))
		if fires and int(msg[2]) == al:
			continue
		if fires and not hb_passes(int(msg[2])):
			hb_kept.erase(int(msg[2]))
			hb_kept[int(msg[2])] = msg
		else:
			keep.append(msg)
	if keep.size() != _Hw.outbound_message_queue.size():
		_Hw.outbound_message_queue = keep


func hb_release(why: String) -> void:
	if hb_by == null:
		return
	var m: Dictionary = hb_by
	hb_by = null
	var kept := hb_kept
	hb_kept = {}
	if host == "cooper":
		vm_hook_coils(self if al_gate else null)
	for c in kept:
		if host == "cooper":
			_Coils.callv(kept[c][0], kept[c][1])
		else:
			_Hw.outbound_message_queue.append(kept[c])
	plog("%s: the balls are let go after %.1f s (%s); ejects sent now: %s" % [m["name"], now_ms() / 1000.0 - hb_at, why,
		kept.keys()])


# the blocks' three: hold_ball, game_sounds, music_duck
func b_hold(m: Dictionary, on: bool) -> void:
	if not on:
		if hb_by == m:
			hb_release("its blocks let them go")
	elif m["running"]:
		hb_hold(m)


func b_heard(m: Dictionary, every: bool) -> void:
	m["mx_heard"] = null if every else []


func b_duck(m: Dictionary, keep: int) -> void:
	m["mx_duck"] = clampi(keep, 0, 100) / 100.0


# ------------------------------------------------------------------ the panel
func _find_fonts() -> void:
	var d := "res://assets/fonts"
	for fn in DirAccess.get_files_at(d):
		var f := fn.trim_suffix(".import").trim_suffix(".remap")
		if f.ends_with(".ttf") or f.ends_with(".otf"):
			fonts[f.get_basename()] = d.path_join(f)


func font(name: String) -> Font:
	if name == "" or not fonts.has(name):
		return null
	var f = load(fonts[name])
	return f if f is Font else null


static func colour(hex: String) -> Color:
	hex = hex.trim_prefix("#")
	if not hex.is_valid_hex_number() or (hex.length() != 6 and hex.length() != 8):
		return Color.WHITE
	return Color.html(hex)


func _make_panel() -> void:
	panel = CanvasLayer.new()
	panel.name = "PadModesPanel"
	panel.layer = 128
	get_tree().root.add_child.call_deferred(panel)
	box = Panel.new()
	box.name = "box"
	panel.add_child(box)
	for k in ["title", "value", "timer"]:
		var l := Label.new()
		l.name = k
		l.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
		l.vertical_alignment = VERTICAL_ALIGNMENT_CENTER
		l.clip_text = true
		box.add_child(l)
		labels[k] = l


func draw() -> void:
	if page_open:      # PAD-2130: the operator's page has the panel
		page_draw()
		return
	if co_until > 0.0:      # PAD-2137: co-op's banner or result, for its seconds
		co_draw()
		return
	if shown == null or not shown["running"] or shown["cfg"].get("panel", "middle") == "none" \
			or (shown["blocks"] != null and not shown["blocks"]["panel_on"]):     # PAD-2039: blocks can hide it
		if panel != null:
			panel.visible = false
		return
	var cfg: Dictionary = shown["cfg"]
	var at := _panel_box(cfg)
	var view: Vector2 = at[0]
	var w: float = at[1]
	var h: float = at[2]
	labels["title"].text = shown["title"]
	var prog = shown["blocks"]["prog"] if shown["blocks"] != null else null      # PAD-2039: a number of its blocks'
	labels["value"].text = commas(prog if prog != null else shown["total"])
	_fit(labels["title"])
	_fit(labels["value"])
	labels["timer"].set_meta("secs", -2)
	_timer(shown)
	_draw_lines(cfg, view, w, h)


# The size of the game's main screen, at the window's top left.  A BoF game draws both of its screens into one window:
# Dune and Labyrinth 1280x720 with a 1280x390 one under it, Winchester 1366x768 with a 1920x720 one to its right.
func _screen() -> Vector2:
	var all := get_viewport().get_visible_rect().size
	if all.x > all.y * 2.4:
		return Vector2(round(all.y * 16.0 / 9.0), all.y)
	if all.x < all.y * 1.3:
		return Vector2(all.x, round(all.x * 9.0 / 16.0))
	return all


# The panel shown and laid out for cfg (a mode's, or the settings page's) -> [view size, width, height]
func _panel_box(cfg: Dictionary) -> Array:
	if panel == null:
		_make_panel()
	panel.visible = true
	var view := _screen()
	var w := view.x * 0.56
	var h := view.y * 0.27
	box.position = Vector2(view.x * 0.22, view.y * PLACES.get(cfg.get("panel", "middle"), 0.36))
	if str(cfg.get("panel_at", "")).strip_edges() != "":      # PAD-2367: the panel's own box, percent of the screen
		var at := _box(cfg["panel_at"])
		box.position = Vector2(view.x * at[0], view.y * at[1]) / 100.0
		w = view.x * at[2] / 100.0
		h = view.y * at[3] / 100.0
	box.size = Vector2(w, h)
	var sb := StyleBoxFlat.new()
	sb.bg_color = colour(cfg.get("panel_color", "000000b0"))
	sb.set_corner_radius_all(int(h * 0.06))
	box.add_theme_stylebox_override("panel", sb)
	# the rows: title (top 45%), the mode's total (36%), its time left (24%)
	_style(labels["title"], cfg.get("font_title", ""), cfg.get("title_color", "ffffff"), w, h, 0.0, 0.45)
	_style(labels["value"], cfg.get("font_value", ""), cfg.get("value_color", "ffdc00"), w, h, 0.42, 0.36)
	_style(labels["timer"], cfg.get("font_timer", ""), cfg.get("timer_color", "ffffff"), w, h, 0.76, 0.24)
	var own := {"title": cfg.get("title_at", ""), "value": cfg.get("value_at", ""), "timer": cfg.get("timer_at", "")}
	for k in labels:      # PAD-2367: a text's own box, percent of the panel
		labels[k].set_meta("high", 0.0)
		if str(own[k]).strip_edges() != "":
			var b := _box(own[k])
			labels[k].add_theme_font_size_override("font_size", 10)      # a label is never lower than its font: fit, then size
			labels[k].set_meta("box", Rect2(w * b[0] / 100.0, h * b[1] / 100.0, w * b[2] / 100.0, h * b[3] / 100.0))
			labels[k].position = labels[k].get_meta("box").position
			labels[k].size = labels[k].get_meta("box").size
			labels[k].set_meta("max", maxi(10, int(h * b[3] / 100.0)))
			labels[k].set_meta("high", h * b[3] / 100.0)
	return [view, w, h]


# PAD-2039: a blocks mode's text lines (words, screen text, counters, award) under the panel; over it at the bottom.
# PAD-2130: the settings page passes its own lines.
func _draw_lines(cfg: Dictionary, view: Vector2, w: float, h: float, lines = null) -> void:
	var got: Array = lines if lines != null else (PadBlocks.screen_lines(shown) if PadBlocks != null else [])
	if got.is_empty():
		if lines_label != null:
			lines_label.visible = false
		return
	if lines_label == null:
		lines_label = RichTextLabel.new()
		lines_label.name = "lines"
		lines_label.bbcode_enabled = true
		lines_label.scroll_active = false
		lines_label.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
		lines_label.mouse_filter = Control.MOUSE_FILTER_IGNORE
		panel.add_child(lines_label)
	lines_label.visible = true
	var lh := view.y * 0.22
	var below: bool = cfg.get("panel", "middle") != "bottom"
	if str(cfg.get("panel_at", "")).strip_edges() != "":      # PAD-2367: over a placed panel that leaves no room under it
		below = box.position.y + h + view.y * 0.01 + lh <= view.y or box.position.y < lh
	lines_label.position = Vector2(box.position.x, box.position.y + h + view.y * 0.01 if below else box.position.y - lh - view.y * 0.01)
	lines_label.size = Vector2(w, lh)
	var f := font(cfg.get("font_value", ""))
	if f != null:
		lines_label.add_theme_font_override("normal_font", f)
	lines_label.add_theme_font_size_override("normal_font_size", int(view.y * 0.034))
	lines_label.add_theme_constant_override("outline_size", maxi(2, int(view.y * 0.006)))
	lines_label.add_theme_color_override("font_outline_color", Color.BLACK)
	var out := PackedStringArray()
	for l in got:
		out.append("[color=#%06x]%s[/color]" % [int(l[1]) & 0xffffff, str(l[0]).replace("[", "[lb]")])
	lines_label.text = "[center]" + "\n".join(out) + "[/center]"


func _style(l: Label, fname: String, rgba: String, w: float, h: float, y0: float, frac: float) -> void:
	l.position = Vector2(w * 0.04, h * y0)
	l.size = Vector2(w * 0.92, h * frac)
	var f := font(fname)
	if f != null:
		l.add_theme_font_override("font", f)
	l.add_theme_color_override("font_color", colour(rgba))
	l.set_meta("max", int(h * frac * 0.78))
	l.add_theme_font_size_override("font_size", int(h * frac * 0.78))


func _fit(l: Label) -> void:
	# shrink the text to the row's width (Label has no auto-size in Godot 4.1)
	var f: Font = l.get_theme_font("font")
	var size: int = l.get_meta("max")
	var high: float = l.get_meta("high", 0.0)      # PAD-2367: a placed text also keeps to its box's height
	var wide: float = l.get_meta("box").size.x if high > 0.0 else l.size.x
	while size > 10:
		var s := f.get_string_size(l.text, HORIZONTAL_ALIGNMENT_LEFT, -1, size)
		if s.x <= wide and (high <= 0.0 or s.y <= high):
			break
		size -= 2
	l.add_theme_font_size_override("font_size", size)
	if high > 0.0:
		l.position = l.get_meta("box").position
		l.size = l.get_meta("box").size


func _timer(m: Dictionary) -> void:
	var l: Label = labels["timer"]
	var secs := int(ceil(maxf(0.0, m["left"]))) if m["seconds"] > 0 else -1
	if l.get_meta("secs", -2) == secs:
		return
	l.set_meta("secs", secs)
	l.text = "" if secs < 0 else str(secs)
	if l.get_meta("high", 0.0) > 0.0:      # PAD-2367
		_fit(l)


# ------------------------------------------------------------------ PAD-2039: what a mode made of blocks asks of the game
# (pad_blocks.gd's host, as padblocks_proc.py's Host and PadModes.cs's BlocksHost)
# The clock our modes go by, in ms. In a run Try it watches, the time the game was paused is taken off (PAD-2392).
func now_ms() -> int:
	var t := Time.get_ticks_msec()      # first the clock, then the pause: a pause between them only takes more off
	if blocks == null or blocks.watched.is_empty():
		return t
	clock_was = maxi(clock_was, t - blocks.frozen_ms())
	return clock_was


func b_now() -> float:
	return now_ms() / 1000.0


func b_log(msg: String) -> void:
	plog(msg)


func b_playing() -> bool:
	return playing()


func b_in_game() -> bool:
	return playing()


func b_can_start(m: Dictionary) -> bool:
	return playing() and _blocked(m) == ""


func b_start(m: Dictionary, why: String) -> void:
	plog("%s: started by %s" % [m["name"], why])
	_earned(m, why)


func b_stop(m: Dictionary, why: String) -> void:
	_stop(m, why)


func b_award(points: int) -> int:
	return _award(points)


func b_balls() -> int:
	return _balls_in_play()


func b_player() -> int:
	return _Game.current_player_index + 1


func b_multiball(m: Dictionary, balls: int, save: int) -> void:
	var have := maxi(1, _balls_in_play())
	var got := (": " + _add_balls(balls - have)) if balls > have else ""
	plog("%s: multiball, %d balls asked for (%d in play), ball save %d s%s" % [m["name"], balls, have, save, got])
	if save > 0:
		_save(m, save)


func b_ball_save(m: Dictionary, secs: int) -> void:
	_save(m, secs)


# PAD-2743: the seconds the game's own ball save has left, 0 when it is off, -1 where there is none to ask
func b_save_left() -> float:
	var t = _trough()
	if t == null or not t.has_method("start_ball_save") or not t.has_method("disable_ball_save") or t.get("ball_save_timer") == null:
		return -1.0
	return maxf(0.0, t.ball_save_timer) if t.ball_save_active else 0.0


func b_save_set(secs: float) -> void:
	var t = _trough()
	if t == null:
		return
	if secs <= 0.0:
		t.disable_ball_save()
	elif t.ball_save_active and t.ball_save_timer > 0.0:
		t.ball_save_timer = secs
	else:
		t.start_ball_save(secs, true)


func b_game_sound(m: Dictionary, name: String) -> void:
	_sound(m, "blocks", name)


func b_file_sound(m: Dictionary, name: String) -> void:
	_sound_file(m, "blocks", name)


# "": back to the mode's own music
func b_music(m: Dictionary, name: String) -> void:
	if m["music_player"] != null:
		_music(m, false)
	m["music"] = name if name != "" else m["music0"]
	if m["music"] != "":
		_music(m, true)


# ms 0: a pulse; else held (only the port's hold-safe coils reach here held) and let go after ms
# PAD-2691: is the switch made: 1, 0, or -1 not one of this game's
func b_switch_on(name: String) -> int:
	var n := find_switch(name)
	return -1 if n < 0 else 1 if al_closed(n) else 0


func b_coil(m: Dictionary, name: String, ms: int) -> void:
	var c := _const_of(_Coils, name.replace(" ", "_"))
	if c < 0:
		plog("%s: coil %s is not one of this game's coils" % [m["name"], name])
		return
	if ms > 0:
		ms = clampi(ms, 100, 5000)
		_coil_hold(c, 25)
		b_held.append([m, c, name, b_now() + ms / 1000.0])
		plog("%s: coil %s held %d ms (Coils.dangerous_hold 25%%, released by us)" % [m["name"], name, ms])
		return
	if _Coils.has_method("pulse"):
		_Coils.pulse(c)
	else:      # PAD-2516: Bon Jovi
		_Coils.fire(c)
	plog("%s: coil %s pulsed (Coils.pulse)" % [m["name"], name])


# our colour (0xRRGGBB) on a lamp at LED_PRI, or -1: handed back
func b_paint(name, rgb: int) -> void:
	if name == null:
		return
	var n := _const_of(_Leds, str(name).replace(" ", "_"))
	if n < 0:
		return
	if rgb < 0:
		b_lit.erase(n)
		_led_off(n, LED_PRI, true)
		return
	b_lit[n] = rgb
	_led_on(n, [(rgb >> 16) & 255, (rgb >> 8) & 255, rgb & 255])


func b_has_lamp(name: String) -> bool:      # PAD-2495
	return _const_of(_Leds, name.replace(" ", "_")) >= 0


func b_game_modes() -> Array:
	return _running_modes()


func b_redraw() -> void:
	draw()


# ------------------------------------------------------------ PAD-2369: the blocks' menus, gauge, clips and the rest
const GSHOW_PRI := 980          # the game's own shows a block starts: over the game's, under our lamps (LED_PRI)
const OVER_LAYER := 130         # the menu and the gauge, over the panel (128)
const CLIP_LAYER := 129
var fl_off := false             # our blocks hold the flippers off
var fl_were := false            # ... and they were on when we took them
var fl_at := 0.0
var fl_ending := false          # the ball is over: the game sets the flippers itself
var menu_holds := false         # an open menu holds the balls (hb_hold)
var clip_layer: CanvasLayer = null
var clip_vp = null              # the clip's player, when it plays once
var over_layer: CanvasLayer = null
var over_key := ""
var gshow_kept := {}            # name -> the game's LightShow object, made once


func b_online_add(m: Dictionary, name: String, n: int) -> void:
	var now = feed_count(name, n)
	if now != null:
		plog("\"%s\": online blocks: %s +%d (now %d)" % [m["name"], name, n, now])


func b_video_playing() -> bool:
	return video != null


# the flippers as the blocks want them now: off for a menu that holds the ball or a Flippers off block
func b_flippers() -> void:
	if _Flippers == null:
		return
	var want: bool = blocks != null and blocks.flippers_off() and playing() and video == null
	if want and not fl_off:
		fl_off = true
		fl_were = _Flippers.get("flippers_enabled") == true
		fl_at = b_now()
		_Flippers.disable()
		plog("blocks: the flippers are off")
	elif fl_off and not want:
		_fl_back(playing() and not fl_ending)


func _fl_back(on: bool) -> void:
	if not fl_off:
		return
	fl_off = false
	if on and fl_were:
		_Flippers.enable()
		plog("blocks: the flippers are on")


func b_menu_hold(m: Dictionary, on: bool) -> void:
	if on:
		if hb_by == null:
			hb_hold(m)
			menu_holds = hb_by != null
	elif menu_holds:
		menu_holds = false
		hb_release("the menu closed")


# a video or picture of the mode's own over the whole screen; "" takes it off
func b_clip(m: Dictionary, file: String, loop: bool) -> void:
	clip_vp = null
	if clip_layer != null:
		for n in clip_layer.get_children():
			clip_layer.remove_child(n)
			n.queue_free()
		clip_layer.visible = false
	if file == "":
		return
	if not FileAccess.file_exists(dir.path_join(file)):
		plog("%s: clip %s is not in the modes folder" % [m["name"], file])
		return
	if clip_layer == null:
		clip_layer = CanvasLayer.new()
		clip_layer.layer = CLIP_LAYER
		add_child(clip_layer)
	clip_layer.visible = true
	_over_rect(clip_layer, [0, 0, 100, 100], Color.BLACK)
	if file.get_extension().to_lower() == "ogv":
		var vp := _video_node(m, file, [0, 0, 100, 100], loop, [clip_layer, Vector2.ZERO])
		if not loop:
			clip_vp = vp
		return
	var img := Image.load_from_file(dir.path_join(file))
	if img == null:
		plog("%s: clip %s could not be read" % [m["name"], file])
		return
	var tr := TextureRect.new()
	tr.texture = ImageTexture.create_from_image(img)
	tr.expand_mode = TextureRect.EXPAND_IGNORE_SIZE
	tr.stretch_mode = TextureRect.STRETCH_KEEP_ASPECT_CENTERED
	tr.size = _screen()
	clip_layer.add_child(tr)


# One of the game's own light shows (assets/lampshows), once -> {on, stop}, or {why} when it cannot play
func b_game_show(_m: Dictionary, name: String) -> Dictionary:
	var sh = gshow_kept.get(name)
	if sh == null:
		var LS = null
		for p in ["res://cooper/scripts/objects/lightshow_object.gd", "res://BICS_cooper/scripts/objects/lightshow_object.gd",
				"res://scripts/objects/lightshow_object.gd"]:
			if LS == null and ResourceLoader.exists(p):
				LS = load(p)
		if LS == null:
			return {"why": "this game has no light show player"}
		var path := "res://assets/lampshows/%s.gd" % name
		if not ResourceLoader.exists(path):
			return {"why": "the game has no show of that name"}
		var foo = load(path).new()
		var acts = foo.get("actions")
		if not (acts is Array) or acts.is_empty():
			return {"why": "it has no steps"}
		sh = LS.new(acts, foo.get("all_leds"))
		if not (foo is RefCounted):
			foo.free()
		gshow_kept[name] = sh
	sh.play(GSHOW_PRI, false, 1)
	return {"on": func(): return sh.running, "stop": func(): sh.stop()}


func _over_rect(into: Node, at: Array, c: Color) -> void:
	var v := _screen()
	var r := ColorRect.new()
	r.color = c
	r.position = Vector2(v.x * at[0] / 100.0, v.y * at[1] / 100.0)
	r.size = Vector2(v.x * at[2] / 100.0, v.y * at[3] / 100.0)
	r.mouse_filter = Control.MOUSE_FILTER_IGNORE
	into.add_child(r)


func _over_text(f: Font, words: String, at: Array, c: Color) -> void:
	var v := _screen()
	var box_size := Vector2(v.x * at[2] / 100.0, v.y * at[3] / 100.0)
	var l := Label.new()
	l.text = words
	l.vertical_alignment = VERTICAL_ALIGNMENT_CENTER
	l.clip_text = true
	l.mouse_filter = Control.MOUSE_FILTER_IGNORE
	if f == null:
		f = ThemeDB.fallback_font
	var size := int(box_size.y * 0.78)
	while size > 10 and (f.get_string_size(words, HORIZONTAL_ALIGNMENT_LEFT, -1, size).x > box_size.x
			or f.get_height(size) > box_size.y):
		size -= 2
	l.add_theme_font_override("font", f)
	l.add_theme_font_size_override("font_size", size)
	l.add_theme_color_override("font_color", c)
	into_over(l, Vector2(v.x * at[0] / 100.0, v.y * at[1] / 100.0), box_size)


func into_over(l: Control, at: Vector2, size: Vector2) -> void:
	over_layer.add_child(l)
	l.position = at
	l.size = size


static func _rgb(n: int) -> Color:
	return Color8((n >> 16) & 255, (n >> 8) & 255, n & 255)


# the open menu and the gauge, drawn again only when what they show changes
func _over_draw() -> void:
	var mv = blocks.menu_view()
	var g = blocks.gauge
	if video != null:
		g = null
	var key := "" if mv == null and g == null else "%s|%s" % [mv,
		[g["pips"], g["rgb"], g["lit"], g["m"]["file"]] if g != null else ""]
	if key == over_key:
		return
	over_key = key
	if over_layer == null:
		over_layer = CanvasLayer.new()
		over_layer.layer = OVER_LAYER
		add_child(over_layer)
	for n in over_layer.get_children():
		over_layer.remove_child(n)
		n.queue_free()
	if g != null:
		var y := 3.0 if str(g["m"]["cfg"].get("panel", "middle")) == "bottom" else 90.0
		_over_rect(over_layer, [29, y, 42, 7], Color8(0, 0, 0, 200))
		var step: float = 40.0 / float(g["pips"])
		for i in range(g["pips"]):
			_over_rect(over_layer, [30 + step * i + step * 0.08, y + 1.5, step * 0.84, 4],
				_rgb(g["rgb"] if i < g["lit"] else 0x383838))
	if mv != null:
		var f: Font = font(str(blocks.menu["m"]["cfg"].get("font_value", "")))
		var c := _rgb(mv["rgb"])
		var lh := 11.0
		var h: float = lh * (mv["rows"].size() + 1) + 4
		var y := maxf(0.0, (100.0 - h) / 2)
		_over_rect(over_layer, [20, y, 60, h], Color8(0, 0, 0, 235))
		_over_text(f, mv["title"], [22, y + 2, 47, lh], Color.WHITE)
		_over_text(f, str(mv["secs"]), [71, y + 2, 7, lh], c)
		for i in range(mv["rows"].size()):
			var top := y + 2 + lh * (i + 1)
			var row: Array = mv["rows"][i]
			if row[1]:
				_over_rect(over_layer, [22, top + lh * 0.05, 56, lh * 0.9], Color(c.r / 3, c.g / 3, c.b / 3))
			_over_text(f, row[0], [24, top, 52, lh], c if row[1] else Color8(170, 170, 170))


func _over_tick(now: float) -> void:
	if clip_vp != null and not clip_vp.is_playing():
		clip_vp = null
		blocks.clip_over()
	if fl_off:      # the game may switch them on meanwhile (a mode's end, a ball save)
		if now - fl_at >= 1.0:
			fl_at = now
			if _Flippers.get("flippers_enabled") == true:
				fl_were = true
				_Flippers.disable()
		if not blocks.flippers_off() or video != null:
			b_flippers()
	elif blocks.flippers_off():      # a video mode is over
		b_flippers()
	_over_draw()


# held coils let go on time; the lit lamps set again four times a second (the game clears its LED commands at
# each ball start and tilt)
func _b_tick() -> void:
	var now := b_now()
	for i in range(b_held.size() - 1, -1, -1):
		if now >= b_held[i][3]:
			_b_let_go(i)
	if now - b_lit_at < 0.25:
		return
	b_lit_at = now
	for n in b_lit:
		var rgb: int = b_lit[n]
		_led_on(n, [(rgb >> 16) & 255, (rgb >> 8) & 255, rgb & 255])


# the mode ends: the coils its blocks hold let go
func _b_release(m: Dictionary) -> void:
	for i in range(b_held.size() - 1, -1, -1):
		if is_same(b_held[i][0], m):
			_b_let_go(i)


func _b_let_go(i: int) -> void:
	var h: Array = b_held[i]
	b_held.remove_at(i)
	_Coils.release_hold(h[1])
	plog("%s: let go of %s" % [h[0]["name"], h[2]])


static func commas(n: int) -> String:
	var s := str(absi(n))
	var out := ""
	while s.length() > 3:
		out = "," + s.substr(s.length() - 3) + out
		s = s.substr(0, s.length() - 3)
	return ("-" if n < 0 else "") + s + out


# ------------------------------------------------------------------ the port report
func write_port(scored = null) -> void:
	var sw := []
	var ids := {}
	var labs := {}
	var keys: Array = _Switches.items.keys()
	keys.sort()
	for n in keys:
		var it = _Switches.items[n]
		sw.append(it.name)
		ids[it.name] = n
		labs[it.name] = it.get("display_name", it.name)
	var lamps := []
	var consts := own_consts(_Leds)
	for k in consts:
		if typeof(consts[k]) == TYPE_INT:
			lamps.append(k)
	for q in _Leds.get_property_list():      # PAD-2358: the speaker LEDs some games keep as vars
		var pn := str(q["name"])
		if q["usage"] & PROPERTY_USAGE_SCRIPT_VARIABLE and pn.begins_with("SPEAKER_") and _const_of(_Leds, pn) >= 0:
			lamps.append(pn)
	var voice: Array = _Audio.voice_lines.keys()
	voice.sort()
	var effects := []
	for k in _Audio.sfx.keys():
		if not _Audio.voice_lines.has(k):
			effects.append(k)
	effects.sort()
	var paths := {}
	for k in voice:
		paths[k] = str(_Audio.voice_lines[k]).trim_prefix("res://")
	for k in effects:
		var s = _Audio.sfx[k]
		paths[k] = s.resource_path.trim_prefix("res://") if s is Resource else str(s)
	var gm := []
	var gm_types := {}
	for k in _Modes.all_modes:
		gm.append(k)
		gm_types[k] = [int(_Modes.all_modes[k].mode_type), int(_Modes.all_modes[k].priority)]
	var fl := fonts.keys()
	fl.sort()
	var p := {
		"engine": "godot", "runtime": VERSION,
		"godot": Engine.get_version_info().string, "game_title": _Game.game_title, "game_version": _game_version(),
		"switches": sw, "switch_ids": ids, "switch_labels": labs,
		"lamps": lamps, "sounds": voice + effects, "voice_lines": voice.size(), "sound_paths": paths,
		"game_modes": gm, "game_mode_types": gm_types, "fonts": fl,
	}
	# PAD-2156: every coil the game names, with its own pulse ms (the port picks the ones a mode may fire)
	var coil_ms := {}
	var cc := own_consts(_Coils)
	for k in cc:
		if typeof(cc[k]) == TYPE_INT and _Coils.items.has(cc[k]):
			coil_ms[k] = _coil_own_ms(cc[k])
	p["coil_names"] = coil_ms
	if not _Coils.has_method("pulse"):      # PAD-2516: Bon Jovi's board only fires timed pulses, nothing holds a coil on,
		# and its boards fire coils by themselves (ARM:COIL), so a video mode could not keep the ball still
		p["keys_not_here"] = ["coil_hold", "coil_hold_on", "video_mode"]
	if scored != null:
		p["points_scale_measured"] = {"asked": 1000, "scored": scored, "multiplier": _multiplier()}
	var f := FileAccess.open(port_path, FileAccess.WRITE)
	if f == null:
		plog("port report: cannot write %s" % port_path)
		return
	f.store_string(JSON.stringify(p, " ", false))
	f.close()
	plog("port report written to %s: %d switches, %d lamps, %d sounds (%d voice), %d game modes, %d fonts" % [
		port_path, sw.size(), lamps.size(), voice.size() + effects.size(), voice.size(), gm.size(), fl.size()])


# ------------------------------------------------------------------ the input trace (PAD-1806)
# Every switch edge of each game (Warden.sw_active / sw_inactive: the board's own numbers, the ones
# the rig's control socket takes), the switches closed as it starts, each ball's end with the
# scores, the game's end, and this runtime's own mode lines - all on Time.get_ticks_msec(), in the
# lines Stern's runtime writes (tools/spike2_emu/modes/sdk/MODE_SDK.md "The input trace"), so the
# Emulate tab's Replay a machine game plays it on the rig. Written to /game/logs/pad_input_trace at
# each ball's end, the game's end and every 2 s between; past 2 MB it moves to .1 at the next game's start. At the
# game's end, with a USB stick in (/game/media, where the game itself copies its error log), the
# trace, the mode log and the settings as the game found them (copied aside as it starts) go on the
# stick in pad_logs/. On a Barrels of Fun machine (PAD-2376) it is all in the pad folder of the game's user
# folder, where Grab logs takes it. pad/modes/no_input_trace
# turns it off.
const TRACE_MAX := 2 * 1024 * 1024
const TRACE_LEAD_MS := 15000
const TRACE_FLUSH_MS := 2000
const SETTINGS_AT_START := "/game/logs/pad_game_settings"
var trace_key := "looney"            # the rig's name for the title (spktitles.py); BoF: title.cfg's trace_game
var trace_settings := SETTINGS_AT_START
const STICK := "/game/media"
const SETTINGS_DIRS := ["/game/code/config", "/game/audits", "/game/game_settings"]
var trace_on := false
var trace_path := "/game/logs/pad_input_trace"
var trace_lead := []                 # [[ms, line]]: edges outside a game, the last TRACE_LEAD_MS
var trace_buf := PackedStringArray()
var trace_in_game := false
var trace_game := 0
var trace_balls := 0
var trace_scores := [0, 0, 0, 0]
var trace_us := 0                    # what writing it cost, in microseconds
var trace_flushed_at := 0
var trace_say := OS.get_environment("PAD_TRACE_SCORES") == "1"     # PAD-2469: every change of the score, for a video of a replay


## On a replay's clock (PAD_SPEED, tools/replay/replayclock.py): how far apart the game's frames are, in ms of its own
## time, for the feeder to slow a game that can't keep up. A long gap counts by its length. Never on a machine.
var beat_path := OS.get_environment("PAD_SPEED")
var beat_at := -1
var beat_sum := 0
var beat_sq := 0


func _beat() -> void:
	var ms := Time.get_ticks_msec()
	var gap := ms - beat_at if beat_at >= 0 else 0
	beat_at = ms
	if gap <= 0:
		return
	beat_sum += gap
	beat_sq += gap * gap
	if beat_sum < 500:
		return
	var f := FileAccess.open(beat_path, FileAccess.READ_WRITE)
	if f != null:
		f.seek(16)
		f.store_32(beat_sq / beat_sum)
		f.close()
	beat_sum = 0
	beat_sq = 0


func _trace_join() -> void:
	if host == "cooper":               # Barrels of Fun: no /game, all of it beside the mode log (PAD-2376)
		if trace_key == "looney":
			trace_key = str(_Game.game_title).to_lower().replace(" ", "_")
		trace_path = here.path_join("pad_input_trace")
		trace_settings = here.path_join("pad_game_settings")
	if FileAccess.file_exists(dir.path_join("no_input_trace")):
		plog("input trace: off (%s/no_input_trace)" % dir)
		return
	if OS.has_environment("PAD_INPUT_TRACE"):
		trace_path = OS.get_environment("PAD_INPUT_TRACE")
	trace_on = true
	_Hw.sw_active.connect(func(sw): _trace_edge(sw, true))
	_Hw.sw_inactive.connect(func(sw): _trace_edge(sw, false))
	_Ev.game_started.connect(_trace_game_start)
	_Ev.ball_ending.connect(_trace_ball_end)
	_Ev.game_ended.connect(_trace_game_over)
	plog("input trace: every switch edge of each game to %s" % trace_path)


func _trace_edge(sw, on: bool) -> void:
	var ms := Time.get_ticks_msec()
	var line := "[sw] %d ms %s%dh" % [ms, "+" if on else "-", int(sw)]
	if trace_in_game:
		trace_buf.append(line)
		if trace_buf.size() >= 6000:
			_trace_flush()
		return
	trace_lead.append([ms, line])
	while not trace_lead.is_empty() and ms - trace_lead[0][0] > TRACE_LEAD_MS:
		trace_lead.pop_front()


func _trace_scores_now() -> void:
	if _Game.players.is_empty():
		return
	var s := [0, 0, 0, 0]
	for n in range(mini(4, _Game.players.size())):
		s[n] = int(_Game.players[n].data.score)
		if trace_say and trace_in_game and s[n] != int(trace_scores[n]):
			trace_buf.append("[score] %d ms player %d %d" % [Time.get_ticks_msec(), n + 1, s[n]])
	trace_scores = s


func _trace_game_start() -> void:
	if trace_in_game:
		_trace_game_over(true)
	var t0 := Time.get_ticks_usec()
	if FileAccess.file_exists(trace_path):
		var f := FileAccess.open(trace_path, FileAccess.READ)
		if f and f.get_length() > TRACE_MAX:
			f.close()
			DirAccess.rename_absolute(trace_path, trace_path + ".1")
	trace_us = Time.get_ticks_usec() - t0
	var ms := Time.get_ticks_msec()
	trace_game += 1
	trace_balls = 0
	trace_scores = [0, 0, 0, 0]
	trace_in_game = true
	trace_buf = PackedStringArray()
	for e in trace_lead:
		trace_buf.append(e[1])
	trace_lead.clear()
	trace_buf.append("[trace] %d ms game %d start at %d - %s %s, switches 0..127, %s godot" % [
		ms, trace_game, int(Time.get_unix_time_from_system()), trace_key, str(_game_version()),
		"bof" if host == "cooper" else "spooky"])
	var closed := []
	var st = _switch_states()
	for n in (st.keys() if st is Dictionary else range(st.size())):
		if int(st[n]) == 1:
			closed.append(str(n))
	trace_buf.append("[swstate] %d ms closed %s" % [ms, ",".join(closed)])
	trace_flushed_at = ms
	# the settings as this game found them, for its replay (the game's end has changed its audits)
	var sets := ""
	for d in SETTINGS_DIRS:
		sets += " '%s'" % d
	# a Godot game keeps its settings and audits in user:// (Looney Tunes: app_userdata/GDToons/*.cfg)
	var user_dir := OS.get_user_data_dir()
	var user_to := trace_settings.path_join("app_userdata" if host == "cooper" else "user").path_join(user_dir.get_file())
	OS.create_process("/bin/sh", ["-c", ("rm -rf '%s'; mkdir -p '%s' || exit 0; " +
		"for s in%s; do [ -d \"$s\" ] && cp -rf \"$s\" '%s/'; done; " +
		"mkdir -p '%s' && cp -f '%s'/*.cfg '%s/' 2>/dev/null; true") % [
		trace_settings, trace_settings, sets, trace_settings, user_to, user_dir, user_to]])


func _trace_ball_end() -> void:
	if not trace_in_game:
		return
	_trace_scores_now()
	trace_balls += 1
	trace_buf.append("[trace] %d ms ball_end %d player %d scores %d %d %d %d" % [Time.get_ticks_msec(),
		trace_balls, _Game.current_player_index + 1, trace_scores[0], trace_scores[1], trace_scores[2],
		trace_scores[3]])
	_trace_flush()


func _trace_game_over(cut := false) -> void:
	if not trace_in_game:
		return
	_trace_scores_now()
	trace_buf.append("[trace] %d ms game %d over%s scores %d %d %d %d" % [Time.get_ticks_msec(), trace_game,
		" (cut short)" if cut else "", trace_scores[0], trace_scores[1], trace_scores[2], trace_scores[3]])
	_trace_flush()
	trace_in_game = false
	plog("input trace: game %d written, %d ms of writing" % [trace_game, trace_us / 1000])
	if host == "gdtoons":
		_trace_to_stick()


func _trace_flush() -> void:
	if trace_buf.is_empty():
		return
	var t0 := Time.get_ticks_usec()
	var f: FileAccess
	if FileAccess.file_exists(trace_path):
		f = FileAccess.open(trace_path, FileAccess.READ_WRITE)
		if f:
			f.seek_end()
	else:
		f = FileAccess.open(trace_path, FileAccess.WRITE)
	if f:
		f.store_string("\n".join(trace_buf) + "\n")
		f.close()
	trace_buf = PackedStringArray()
	trace_flushed_at = Time.get_ticks_msec()
	trace_us += Time.get_ticks_usec() - t0


func _trace_to_stick() -> void:
	# in the background (a stick is slow); only when a stick is mounted there, never onto the disk below it
	var dest := STICK.path_join("pad_logs")
	var sh := ("grep -q ' %s ' /proc/mounts || exit 0; D='%s'; mkdir -p \"$D\" || exit 0; " +
		"cp -f '%s' \"$D/\" 2>/dev/null; cp -f '%s.1' \"$D/\" 2>/dev/null; cp -f '%s' \"$D/pad_modes.log\" 2>/dev/null; " +
		"rm -rf \"$D/settings\"; [ -d '%s' ] && cp -rf '%s' \"$D/settings\"; " +
		"printf 'title %s\nversion %s\nruntime godot\n' > \"$D/info.txt\"; sync") % [
		STICK, dest, trace_path, trace_path, log_path, trace_settings, trace_settings, trace_key,
		str(_game_version())]
	var pid := OS.create_process("/bin/sh", ["-c", sh])
	plog("input trace: to the USB stick (%s), pid %d" % [dest, pid])

# ------------------------------------------------------------ PAD-2042: in the place of the game's modes
# Every mode the game starts goes through Modes.add(name) (its mode_controller.gd; add_by_type calls it too).
# The Modes autoload gets a script of ours that extends the game's and looks at add first: a Blocks mode's
# When the game starts one of its modes script runs, and the game's add goes ahead only if it let it run.
const PLACE_SRC := """extends "%s"
var pad_place = null
func _init():
	pass
func add(_name):
	if pad_place != null and pad_place.place_hold(_name):
		return
	super.add(_name)
"""
var place_letting := ""


func _place_install() -> void:
	var game = _Modes.get_script()
	if game == null or game.resource_path == "":
		plog("in the place of the game's modes cannot work: the game's Modes has no script of its own")
		return
	if "pad_place" in _Modes:                # installed by an earlier load of the modes
		_Modes.pad_place = self
		return
	var sub := GDScript.new()
	sub.source_code = PLACE_SRC % game.resource_path
	if sub.reload() != OK:
		plog("in the place of the game's modes cannot work: %s cannot be extended" % game.resource_path)
		return
	var was_changed = _Modes.changed
	var was_modes: Array = _Modes.modes
	var was_all: Dictionary = _Modes.all_modes
	_Modes.set_script(sub)
	var made := 0
	for k in _Modes.all_modes:            # a script's _init ran again: the modes it made are not the game's
		var n = _Modes.all_modes[k]
		if n != null and n != was_all.get(k) and is_instance_valid(n) and not n.is_inside_tree():
			n.free()
			made += 1
	_Modes.changed = was_changed
	_Modes.modes = was_modes
	_Modes.all_modes = was_all
	_Modes.pad_place = self
	plog("in the place of the game's modes: %s add() is looked at first (%d mode(s) kept%s)"
		% [game.resource_path, was_all.size(), (", %d made again and freed" % made) if made else ""])


# Modes.add(name) by the game: true holds it off.
func place_hold(name) -> bool:
	if str(name) == place_letting:
		return false
	var key := str(name)
	var k := place_key(key)
	if place_trace:
		plog("the game starts its %s%s" % [key, "" if playing() else " (no ball in play)"])
	# a game on, its ball about to start (its Skillshot comes a moment before ball_started): a start something
	# takes the place of waits for the ball, then is looked at
	if not ball_live and _Game.gameplay_active and _Game.current_player != null \
			and (all.any(func(x): return k in x["in_place"]) or (blocks != null and blocks.claims(key))):
		if place_early.is_empty():
			place_early_at = Time.get_ticks_msec()
		place_early.append(key)
		return true
	for m in all:      # a mode of ours whose in_place_of names it starts instead
		if m["running"] or not (k in m["in_place"]):
			continue
		if not playing():
			return false
		var no := _blocked(m)
		if no != "":
			plog("%s: the game's %s started as it always does - ours not started (%s)" % [m["name"], key, no])
			if hold != null:
				hold.came(k)      # PAD-2487
			return false
		plog("%s: the game's %s held off - ours starts in its place" % [m["name"], key])
		_earned(m, "in the place of %s" % key, true)
		return true
	if blocks != null and blocks.place(key, func(): _place_go(key)):
		return true
	if hold != null:
		hold.came(k)      # PAD-2487
	return false


# a game mode's name as in_place_of and the game compare it (case and spaces aside)
static func place_key(s) -> String:
	return "_".join(str(s).to_lower().split(" ", false))


var place_early := []      # the game's starts held for the ball about to start (place_hold)
var place_early_at := 0


# The ball started (now), or none did in 2 s: the starts held for it go on
func _place_early(now: bool) -> void:
	var l := place_early.duplicate()
	place_early.clear()
	for key in l:
		if now and place_hold(key):
			continue
		if not now:
			plog("the game's %s: no ball started - it starts as it always does" % key)
		_place_go(key)


var place_trace := false   # PAD-2042 proofs: a trace_place file in the mode folder logs every start the game makes


func _place_go(key: String) -> void:
	place_letting = key
	_Modes.add(key)
	place_letting = ""


# ------------------------------------------------------------------ mode boards (PAD-2293)
# A mode a group shares can have a board: a page on a server of the group's own (pinball_decryptor/mode_board_server.py)
# that ranks each machine by its best run.  scorefeed.cfg has a line for each board this machine joined:
#   board <http://a.b.c.d[:port][/path]>|<board id>|<the machine's key>|<the mode's rules>|<machine>|<mode>
# At a game's end each board whose mode was played gets one signed post, apart from the feed's report.  The contract is
# tools/jjp_emu/mode_board.h's.  The key is never sent and never logged.
#
# PAD-2629: a board can be a challenge of the week, modes that take turns, a week each (_wk_tick, below):
#   weekly <board id>|<the week it began>|<how many modes take turns>
#   weekmode <board id>|<which turn, from 0>|<the mode's rules>|<mode>
const BOARDS_MAX := 4
const BOARD_POINTS := 10000000000000
const BOARD_SECONDS := 86400
const BOARD_TRIES := 3
const BOARD_WHY := {403: "the board does not know this machine or its key",
	409: "this copy of the mode has other rules than the board's", 422: "the run does not count on this board",
	429: "too many posts at once"}
var board_http: HTTPRequest = null
var boards := []              # {url, id, key (32 bytes), rules, machine, mode}
var board_title := ""
var board_port := ""
var board_games := 0
var board_in_game := false
var board_best := {}          # this game's best runs: board id -> {player (1 up): [points, won, seconds]}
var board_scores := [0, 0, 0, 0]
var board_players := 0
var board_said := 0           # the game whose refusal was logged
var board_queue := []         # [board, game number, body]
var board_item = null         # the one being sent: [board, game number, body, tries]
var board_busy := false
var board_retry_at := 0


static func board_sha(data: PackedByteArray) -> PackedByteArray:
	var h := HashingContext.new()
	h.start(HashingContext.HASH_SHA256)
	h.update(data)
	return h.finish()


# The hex HMAC-SHA256 of body under a 32-byte key (RFC 2104)
static func board_sign(key: PackedByteArray, body: PackedByteArray) -> String:
	var a := PackedByteArray()
	var b := PackedByteArray()
	for i in range(64):
		var k: int = key[i] if i < key.size() else 0
		a.append(k ^ 0x36)
		b.append(k ^ 0x5c)
	a.append_array(body)
	b.append_array(board_sha(a))
	return board_sha(b).hex_encode()


# What follows "board " on a line -> the board, or what is wrong with it (never the key)
static func board_line(text: String):
	var p := text.split("|", true, 5)
	var re := RegEx.new()
	if p.size() != 6 or "" in p:
		return "the line is not one the app writes"
	for x in [[1, 16], [2, 64], [3, 16]]:
		re.compile("^[0-9a-f]{%d}$" % x[1])
		if re.search(p[x[0]]) == null:
			return "its id, rules or key is not one"
	re.compile("^http://(\\d{1,3})\\.(\\d{1,3})\\.(\\d{1,3})\\.(\\d{1,3})(:(\\d{1,5}))?(/\\S*)?$")
	var m := re.search(p[0])
	var good := m != null
	if good:
		for i in range(1, 5):
			good = good and int(m.get_string(i)) <= 255
		good = good and (m.get_string(6) == "" or (int(m.get_string(6)) > 0 and int(m.get_string(6)) < 65536))
	if not good:
		return "its address is not an http:// one with an IPv4 server"
	return {"url": p[0], "id": p[1], "key": p[2].hex_decode(), "rules": p[3], "machine": p[4], "mode": p[5]}


func _board_join() -> void:
	var p := dir.path_join("scorefeed.cfg")
	if not FileAccess.file_exists(p):
		return
	for raw in FileAccess.get_file_as_string(p).split("\n"):
		var ln: String = raw.strip_edges()
		if ln.begins_with("title "):
			board_title = ln.substr(6).strip_edges()
		elif ln.begins_with("port "):
			board_port = ln.substr(5).strip_edges()
		elif ln.begins_with("board "):
			var b = board_line(ln.substr(6).strip_edges()) if boards.size() < BOARDS_MAX \
					else "a machine is on up to %d boards" % BOARDS_MAX
			if b is String:
				plog("mode boards: a board line was left out - %s" % b)
				continue
			boards.append(b)
		elif ln.begins_with("weekly ") or ln.begins_with("weekmode "):
			var word := ln.get_slice(" ", 0)
			var why := weekly_line(boards, word, ln.substr(word.length() + 1))
			if why != "":
				plog("mode boards: a %s line was left out - %s" % [word, why])
	if boards.is_empty():
		return
	for b in boards:
		if not b.has("n"):
			plog('mode boards: runs of "%s" are posted to %s as "%s"' % [b["mode"], b["url"], b["machine"]])
	if board_title == "":
		board_title = str(_Game.game_title)
	board_http = HTTPRequest.new()
	board_http.use_threads = true
	board_http.timeout = 5.0
	add_child(board_http)
	board_http.request_completed.connect(_board_done)
	_Ev.game_started.connect(_board_game_start)
	_Ev.game_ended.connect(_board_game_end)
	_wk_join()


func _board_game_start() -> void:
	board_games += 1
	board_in_game = true
	board_best = {}
	board_scores = [0, 0, 0, 0]
	board_players = 1


# The highest score seen for each player (the game empties its players before game_ended)
func _board_read() -> void:
	var n_players: int = mini(4, _Game.players.size())
	for n in range(n_players):
		board_scores[n] = maxi(board_scores[n], int(_Game.players[n].data.score))
	board_players = maxi(board_players, n_players)


# A run of mode m ended: its player's best of the game is kept for the board the mode is on
func _board_result(m: Dictionary, won: bool) -> void:
	if not board_in_game:
		return
	var said := false
	for b in boards:      # every board it is on: two groups can share one mode
		if b["mode"] != m["name"]:
			continue
		var p: int = m.get("run_player", 0)
		var lv := level_of(p)
		if lv[0] != 0 or lv[1] != DF_MEDIUM:
			if board_said != board_games:
				board_said = board_games
				plog("mode boards: player %d's run of %s does not count - %s" % [p + 1, m["name"],
					"the player has a handicap" if lv[0] != 0 else "Custom Mode Difficulty is not Medium"])
			return
		if p < 0 or p > 3:
			return
		var run := [clampi(int(m["total"]), 0, BOARD_POINTS), won,
			clampi(int(Time.get_ticks_msec() / 1000.0 - m["started_at"]), 0, BOARD_SECONDS)]
		if not board_best.has(b["id"]):
			board_best[b["id"]] = {}
		var old = board_best[b["id"]].get(p + 1)
		if old == null or run[0] > old[0] or (run[0] == old[0] and won and not old[1]):
			board_best[b["id"]][p + 1] = run
			if not said:
				plog("mode boards: player %d's best run of %s this game: %d, %d s%s" % [p + 1, m["name"], run[0], run[2],
					", won" if won else ""])
			said = true


func _board_game_end() -> void:
	if not board_in_game:
		return
	_board_read()
	board_in_game = false
	if board_best.is_empty() or pr_game != null:      # PAD-2132: a practice game's runs are nobody's
		return
	var type := "competition" if cp_game else feed_game_type(co_game, board_players)
	if type in ["cooperation", "team"]:
		plog("mode boards: game %d was a %s game - its runs are not for a board" % [board_games, type])
		return
	var id := PackedByteArray()      # this game's own id
	for i in range(16):
		id.append(randi() & 255)
	id = board_sha(id + ("%d %d %s" % [Time.get_ticks_usec(), board_games, Time.get_unix_time_from_system()]).to_utf8_buffer())
	for b in boards:
		if board_best.has(b["id"]):
			_board_put([b, board_games, _board_json(b, type, id.slice(0, 16).hex_encode())])


func _board_json(b: Dictionary, type: String, run: String) -> String:
	var best: Dictionary = board_best[b["id"]]
	var n := board_players
	var results := PackedStringArray()
	for p in range(1, 5):
		if best.has(p):
			n = maxi(n, p)
			results.append('{"player":%d,"points":%d,"won":%s,"seconds":%d}' % [p, best[p][0],
				"true" if best[p][1] else "false", best[p][2]])
	var scores := PackedStringArray()
	for i in range(n):
		scores.append(str(board_scores[i]))
	var t := int(Time.get_unix_time_from_system())
	return ('{"source":"PAD mode board","v":1,"board":"%s","machine":%s,"rules":"%s",%s"mode":%s,"game":%s,"port":%s,' +
		'"game_number":%d,"game_type":"%s","time":%d,"run":"%s","scores":[%s],"results":[%s]}') % [b["id"],
		JSON.stringify(b["machine"]), b["rules"], '"week":%d,' % b["week"] if b.has("n") else "",
		JSON.stringify(b["mode"]), JSON.stringify(board_title),
		JSON.stringify(board_port), board_games, type, t if t > 1000000000 else 0, run, ",".join(scores),
		",".join(results)]


func _board_put(item: Array) -> void:
	if board_queue.size() < 16:
		board_queue.append(item)
		wk_unsent_at = Time.get_ticks_msec()
	else:
		plog("mode boards: game %d DROPPED - 16 posts wait already" % item[1])


func _board_tick() -> void:
	if board_in_game:
		_board_read()
	if board_busy:
		return
	if board_item == null:
		if board_queue.is_empty():
			return
		var it: Array = board_queue.pop_front()
		board_item = [it[0], it[1], it[2], 0]
		board_retry_at = 0
	if Time.get_ticks_msec() < board_retry_at:
		return
	var b: Dictionary = board_item[0]
	var err := board_http.request(b["url"], PackedStringArray(["Content-Type: application/json",
		"User-Agent: PAD-score-feed", "X-PAD-Sign: " + board_sign(b["key"], board_item[2].to_utf8_buffer())]),
		HTTPClient.METHOD_POST, board_item[2])
	if err == OK:
		board_busy = true
	else:
		_board_done(-err, 0, PackedStringArray(), PackedByteArray())


# Up to 3 tries: a server that said no is not asked again, one that is not there (or busy) is
func _board_done(result: int, code: int, _headers, _body) -> void:
	board_busy = false
	var it = board_item
	if it == null:
		return
	if result != HTTPRequest.RESULT_SUCCESS:
		code = 0
	it[3] += 1
	if code >= 200 and code < 300:
		plog("mode boards: game %d posted to the board of %s at %s (HTTP %d): %s" % [it[1], it[0]["mode"], it[0]["url"],
			code, it[2]])
		board_item = null
		wk_unsent_at = Time.get_ticks_msec()
		wk_due[it[0]["id"]] = 0      # PAD-2629: its leader may be another now
		return
	var again: bool = it[3] < BOARD_TRIES and (code == 0 or code >= 500 or code == 429)
	plog("mode boards: game %d not taken by the board of %s on try %d of %d - %s (HTTP %d)%s" % [it[1], it[0]["mode"],
		it[3], BOARD_TRIES, BOARD_WHY.get(code, "the server refused it") if code != 0 else "no answer (result %d)" % result,
		code, "" if again else " - DROPPED"])
	if again:
		board_retry_at = Time.get_ticks_msec() + 10000
	else:
		board_item = null
		wk_unsent_at = Time.get_ticks_msec()


# ------------------------------------------------------------------ the challenge of the week (PAD-2629)
# As tools/jjp_emu/jjp_week.h has it: which week it is, whose turn that makes it, what the board's server says of it
# (GET .../board/<id>/week.txt) and the words of the attract card.  The week turns on Monday 00:00 by the machine's own
# clock, never during a game, while a run is on its way, or under an open start menu.  A clock never set, or over a day
# and a half off, is put right by the server's time (for this alone).
const WK_MODES := 12
const WK_TOPS := 4
const WK_LOOK_MS := 2000
const WK_EVERY_MS := 600000
const WK_RETRY_MS := 60000
const WK_UNSENT_MS := 300000
const WK_SKEW := 129600
var wk_file := "user://pad_weekly.txt"
var wk_boards := []           # the boards of ours whose modes take turns
var wk_http: HTTPRequest = null
var wk_asking = null          # the board asked about now
var wk_tops := {}             # board id -> [[week, points, who, mode]]
var wk_due := {}
var wk_week := -1             # 0: nobody knows
var wk_skew = null            # the server's clock less ours; null: not known
var wk_skewed := false
var wk_wall := []
var wk_look_at := 0
var wk_trouble := false
var wk_unsent_at := 0


# What follows "weekly " or "weekmode " on a line, put on the last board kept: "" or what is wrong with it
static func weekly_line(all_boards: Array, word: String, text: String) -> String:
	var p := text.split("|", true, 2 if word == "weekly" else 3)
	var b: Dictionary = {} if all_boards.is_empty() or p[0].strip_edges() != all_boards[-1]["id"] else all_boards[-1]
	if word == "weekly":
		if b.is_empty():
			return "its board is not on the line before"
		if p.size() != 3 or not p[1].is_valid_int() or not p[2].is_valid_int() or p[1].to_int() < 1 \
				or p[2].to_int() < 2 or p[2].to_int() > WK_MODES:
			return "the line is not one the app writes"
		b["first"] = p[1].to_int()
		b["n"] = p[2].to_int()
		b["week"] = 0
		b["turns"] = {}
		b["mode"] = ""          # nothing counts until the week is known
		return ""
	if not b.has("n"):
		return "its board is not a weekly one"
	var re := RegEx.new()
	re.compile("^[0-9a-f]{16}$")
	if p.size() != 4 or not p[1].is_valid_int() or p[1].to_int() < 0 or p[1].to_int() >= b["n"] \
			or re.search(p[2]) == null or p[3].strip_edges() == "":
		return "the line is not one the app writes"
	b["turns"][p[1].to_int()] = [p[3].strip_edges(), p[2]]
	return ""


# What a card can letter: capitals, digits and the plain signs
static func wk_words(v: String, most: int) -> String:
	var out := ""
	for i in v.length():
		if v.unicode_at(i) >= 32 and v.unicode_at(i) <= 126:
			out += v[i]
	return out.to_upper().strip_edges().left(most).strip_edges()


# "<week>|<points>|<machine>|<mode>" -> [week, points, who, mode], or null
static func wk_top(text: String) -> Variant:
	var p := text.split("|", true, 3)
	if p.size() != 4 or not p[0].is_valid_int() or not p[1].is_valid_int() or p[0].to_int() < 1 or p[1].to_int() < 0:
		return null
	var who := wk_words(p[2], 20)
	return null if who == "" else [p[0].to_int(), p[1].to_int(), who, wk_words(p[3], 39)]


static func _wk_name(v: String) -> String:
	return v.left(39).to_upper()


func _wk_join() -> void:
	for b in boards:
		if b.has("n"):
			wk_boards.append(b)
			wk_tops[b["id"]] = []
			wk_due[b["id"]] = 0
	if wk_boards.is_empty():
		return
	if FileAccess.file_exists(wk_file):       # the last answer: a machine without its network still shows it
		for ln in FileAccess.get_file_as_string(wk_file).split("\n", false):
			var t = wk_top(ln.substr(17))
			if t != null and wk_tops.has(ln.left(16)) and wk_tops[ln.left(16)].size() < WK_TOPS:
				wk_tops[ln.left(16)].append(t)
	wk_http = HTTPRequest.new()
	wk_http.use_threads = true
	wk_http.timeout = 6.0
	wk_http.body_size_limit = 2048
	add_child(wk_http)
	wk_http.request_completed.connect(_wk_got)
	for b in wk_boards:       # its attract card; the words are made as it comes up
		at_items.append({"kind": 2, "file": "", "lines": [], "secs": 8.0, "tex": null, "bad": false, "week": b})
	plog("weekly challenge: on - the leader and last week's winner are shown between games")


func _wk_keep() -> void:
	var text := ""
	for b in wk_boards:
		for t in wk_tops[b["id"]]:
			text += "%s %d|%d|%s|%s\n" % [b["id"], t[0], t[1], t[2], t[3]]
	var f := FileAccess.open(wk_file + ".new", FileAccess.WRITE)
	if f != null:
		f.store_string(text)
		f.close()
		if DirAccess.rename_absolute(wk_file + ".new", wk_file) == OK:
			return
	plog("weekly challenge: %s could not be written" % ProjectSettings.globalize_path(wk_file))


func _wk_top_of(b: Dictionary, week: int) -> Variant:
	for t in wk_tops[b["id"]]:
		if t[0] == week:
			return t
	return null


# the seconds since 1970 as the machine's own time zone counts them
func _wk_clock() -> int:
	return int(Time.get_unix_time_from_system())


# The week it is, 0 when nobody knows
func _wk_now() -> int:
	var wall := _wk_clock()
	var ms := Time.get_ticks_msec()
	if wk_wall != []:      # the clock was put forward or back: the server's say is old
		var moved: int = wall - wk_wall[0] - int((ms - wk_wall[1]) / 1000.0)
		if absi(moved) > 3600:
			plog("weekly challenge: the machine's clock moved by %d seconds" % moved)
			wk_skew = null
			for id in wk_due:
				wk_due[id] = 0
	wk_wall = [wall, ms]
	var zone: int = int(Time.get_time_zone_from_system()["bias"]) * 60
	var is_set: bool = Time.get_datetime_dict_from_unix_time(wall + zone)["year"] >= 2024
	var skewed: bool = wk_skew != null and (not is_set or absi(wk_skew) > WK_SKEW)
	if skewed != wk_skewed:
		wk_skewed = skewed
		plog(("weekly challenge: the machine's clock is %d seconds off the server's - the week goes by the server's" if skewed
			else "weekly challenge: the week goes by the machine's clock (%d seconds off the server's)") % (0 if wk_skew == null else wk_skew))
	if not skewed and not is_set:
		return 0
	var used: int = wall + zone + (wk_skew if skewed else 0)
	if Time.get_datetime_dict_from_unix_time(used)["year"] < 2024:
		return 0
	@warning_ignore("integer_division")
	return (used / 86400 + 3) / 7


func _wk_look() -> void:
	var week := _wk_now()
	if week == wk_week:
		return
	wk_week = week
	if week == 0:
		plog("weekly challenge: the machine's clock was never set - every mode is offered and none counts until the "
			+ "board's server answers")
	for b in wk_boards:
		b["week"] = week
		b["mode"] = ""
		wk_due[b["id"]] = 0
		if week == 0:
			continue
		var turn: int = posmod(week - b["first"], b["n"])
		if b["turns"].has(turn):
			b["mode"] = b["turns"][turn][0]
			b["rules"] = b["turns"][turn][1]
		var m := RegEx.create_from_string("^http://([^/]*)").search(b["url"]).get_string(1)
		plog("weekly challenge: week %d has %s (turn %d of %d), its best run goes to http://%s as %s" % [week,
			b["mode"] if b["mode"] != "" else "a mode this machine does not have", turn + 1, b["n"],
			m if ":" in m else m + ":80", b["machine"]])
		var won = _wk_top_of(b, week - 1)
		if won != null:
			plog("weekly challenge: last week's winner is %s with %d" % [won[2], won[1]])


# Why the mode of this name may not start now: another mode has the week; "" when it may
func wk_hold(name_: String) -> String:
	var waits := false
	var key := _wk_name(name_)
	for b in wk_boards:
		if b["week"] == 0:
			continue
		if b["mode"] != "" and _wk_name(b["mode"]) == key:
			return ""
		for k in b["turns"]:
			waits = waits or _wk_name(b["turns"][k][0]) == key
	return "it waits for its week" if waits else ""


# the game types on offer: one whose mode waits for its week is not
func gt_open() -> Array:
	return gt_items if wk_boards.is_empty() else gt_items.filter(func(m): return wk_hold(m["name"]) == "")


func _wk_tick() -> void:
	if wk_boards.is_empty() or board_in_game:
		return
	var now := Time.get_ticks_msec()
	if wk_week < 0 or now - wk_look_at >= WK_LOOK_MS:
		var wait: bool = (board_item != null or not board_queue.is_empty()) and now - wk_unsent_at < WK_UNSENT_MS
		if not wait and not pr_open:
			wk_look_at = now
			_wk_look()
	if wk_asking != null:
		return
	for b in wk_boards:
		if now < wk_due[b["id"]]:
			continue
		var url: String = b["url"]
		url = url.left(url.rfind("/") + 1) if "/" in url.substr(7) else url + "/"
		wk_asking = b
		if wk_http.request("%sboard/%s/week.txt" % [url, b["id"]], PackedStringArray(["User-Agent: PAD-mode-board"])) != OK:
			_wk_got(HTTPRequest.RESULT_CANT_CONNECT, 0, PackedStringArray(), PackedByteArray())
		return


func _wk_got(result: int, code: int, _headers, body: PackedByteArray) -> void:
	var b: Dictionary = wk_asking
	wk_asking = null
	var why := ""
	var tops := []
	var when := 0
	if code == 404:
		why = "it does not keep this board"
	elif code != 0 and code != 200:
		why = "it refused"
	elif result != HTTPRequest.RESULT_SUCCESS:
		why = "half an answer" if code == 200 else "it did not answer"
	else:
		var lines := body.get_string_from_ascii().split("\n", false)
		var m := RegEx.create_from_string("^PADWEEK1 \\d{1,6}\\|(\\d{1,10})\\s*$").search(lines[0] if lines.size() > 0 else "")
		when = m.get_string(1).to_int() if m != null else 0
		if when < 1 or when > 0x7fffffff:
			why = "the answer is no week's scores"
		for ln in lines:
			var t = wk_top(ln.substr(4)) if ln.begins_with("top ") else null
			if t != null and tops.size() < WK_TOPS:
				tops.append(t)
	if why != "":
		wk_due[b["id"]] = Time.get_ticks_msec() + WK_RETRY_MS
		if not wk_trouble:
			plog("weekly challenge: %s gave no scores - %s" % [b["url"], why])
		wk_trouble = true
		return
	wk_trouble = false
	wk_due[b["id"]] = Time.get_ticks_msec() + WK_EVERY_MS
	wk_skew = when - _wk_clock()
	if tops == wk_tops[b["id"]]:
		return
	wk_tops[b["id"]] = tops
	for t in tops:
		plog("weekly challenge: week %d's best is %s with %d, %s" % [t[0], t[2], t[1], t[3]])
	_wk_keep()


# The attract card of a board: this week's mode and its leader, then last week's winner; [] while the week is not known
func wk_card(b: Dictionary) -> Array:
	if wk_week <= 0:
		return []
	var t = _wk_top_of(b, wk_week)
	var won = _wk_top_of(b, wk_week - 1)
	var mode: String = b["mode"] if b["mode"] != "" else str(t[3]) if t != null else ""
	var out := []
	if mode != "":
		out = ["THIS WEEK: " + wk_words(mode, 39), "%s  %s" % [t[2], commas(t[1])] if t != null else "NO SCORE YET"]
	if won != null:
		out += ["LAST WEEK'S WINNER", "%s  %s" % [won[2], commas(won[1])]]
	return out


# ------------------------------------------------------------------ the score feed (PAD-2101)
# The Network tab's Score feed: modes/scorefeed.cfg (pinball_decryptor/plugins/mode_feed.py) names the owner's server;
# each game's final scores are posted there as Stern's are (PAD-1204), and with "live" each thing that happens while
# it is played (PAD-1575).  One post at a time by an HTTPRequest of our own: a report gets up to 3 tries 10 s apart,
# 5 s each; a live event one try of 1.5 s, and one not taken holds the next ones back 5 s.  The game never waits.
const FEED_TRIES := 3
var feed_http: HTTPRequest = null
var feed_url := ""
var feed_title := ""
var feed_port := ""
var feed_live := false
var feed_games := 0
var feed_seq := 0
var feed_in_game := false
var feed_scores := [0, 0, 0, 0]
var feed_players := 0
var feed_player := 0
var feed_ball := 0
var feed_score_at := 0
var feed_sent := []           # PAD-2633: the players and scores last sent live
var feed_running := []        # PAD-2633: the modes said to run
var feed_hold_until := 0
var feed_queue := []          # [kind ("report" / "live"), game number or event, body]
var feed_item = null          # the one being sent: [kind, what, body, tries]
var feed_busy := false
var feed_retry_at := 0
# PAD-2137: online co-op (scorefeed.cfg's online / team / machine / key lines) and this game's online counts
const FEED_COUNTS_MAX := 8
var feed_campaign := ""
var feed_team := ""
var feed_machine := ""
var feed_key := ""
var feed_counts := []          # [[name, n]] in the order first counted
var feed_counts_full_said := false


func _feed_join() -> void:
	var p := dir.path_join("scorefeed.cfg")
	if not FileAccess.file_exists(p):
		return
	var off := false
	for raw in FileAccess.get_file_as_string(p).split("\n"):
		var ln: String = raw.strip_edges()
		if ln.begins_with("feed "):
			feed_url = ln.substr(5).strip_edges()
		elif ln.begins_with("title "):
			feed_title = ln.substr(6).strip_edges()
		elif ln.begins_with("port "):
			feed_port = ln.substr(5).strip_edges()
		elif ln == "live":
			feed_live = true
		elif ln == "off":
			off = true
		elif ln.begins_with("online "):      # PAD-2137
			feed_campaign = ln.substr(7).strip_edges()
		elif ln.begins_with("team "):
			feed_team = ln.substr(5).strip_edges()
		elif ln.begins_with("machine "):
			feed_machine = ln.substr(8).strip_edges()
		elif ln.begins_with("key "):
			feed_key = ln.substr(4).strip_edges()
	if off:
		plog("score feed: off (scorefeed.cfg says so)")
		return
	if feed_url == "":
		plog("score feed: scorefeed.cfg names no address - nothing is sent")
		return
	var re := RegEx.new()
	re.compile("^http://(\\d{1,3})\\.(\\d{1,3})\\.(\\d{1,3})\\.(\\d{1,3})(:(\\d{1,5}))?(/\\S*)?$")
	var m := re.search(feed_url)
	var good := m != null
	if good:
		for i in range(1, 5):
			good = good and int(m.get_string(i)) <= 255
		good = good and (m.get_string(6) == "" or (int(m.get_string(6)) > 0 and int(m.get_string(6)) < 65536))
	if not good:
		plog("score feed: %s is not an http:// address with an IPv4 server - nothing is sent" % feed_url)
		return
	if feed_title == "":
		feed_title = str(_Game.game_title)
	feed_http = HTTPRequest.new()
	feed_http.use_threads = true
	add_child(feed_http)
	feed_http.request_completed.connect(_feed_done)
	_Ev.game_started.connect(_feed_game_start)
	_Ev.ball_started.connect(_feed_ball_start)
	_Ev.ball_ending.connect(_feed_ball_end)
	_Ev.game_ended.connect(_feed_game_end)
	if feed_live:
		_nm_join()      # PAD-2467
		_chat_join()    # PAD-2580
	plog("score feed: armed - each game's scores to %s%s" % [feed_url, " (and the live events)" if feed_live else ""])
	if feed_campaign != "":
		plog('score feed: online co-op - campaign "%s", team "%s", machine "%s"%s' % [feed_campaign, feed_team,
			feed_machine, ", with a join key" if feed_key != "" else ""])


# The highest score seen for each player (the game empties its players before game_ended); true if one rose.
func _feed_read() -> bool:
	var rose := false
	var n_players: int = _Game.players.size()
	for n in range(mini(4, n_players)):
		var v := int(_Game.players[n].data.score)
		if v > feed_scores[n]:
			feed_scores[n] = v
			rose = true
	feed_players = maxi(feed_players, mini(4, n_players))
	return rose


func _feed_game_start() -> void:
	if feed_in_game:
		plog("score feed: game %d started over before its end - not reported" % feed_games)
	feed_games += 1
	feed_in_game = true
	feed_scores = [0, 0, 0, 0]
	feed_players = 1
	feed_player = 0
	feed_ball = 0
	feed_running = []
	feed_counts = []      # PAD-2137: each game counts from nothing
	feed_counts_full_said = false
	nm_game_start()      # PAD-2467
	_feed_live("game_start")


func _feed_ball_start(_shoot_again = null) -> void:
	if not feed_in_game:
		return
	_feed_read()
	var was := feed_player
	feed_player = _Game.current_player_index + 1
	feed_ball = int(_Game.ball)
	if was != 0 and feed_player != was:
		_feed_live("player_change")
	_feed_live("ball_start")
	nm_turn(feed_player)      # PAD-2467


func _feed_ball_end() -> void:
	if feed_in_game:
		_feed_read()
		_feed_live("ball_end")


func _feed_game_end() -> void:
	if not feed_in_game:
		return
	_feed_read()
	_feed_modes([])      # PAD-2633: a mode's end goes out before the game's
	feed_in_game = false
	_feed_live("game_end")
	if pr_game != null:      # PAD-2132
		plog("score feed: game %d was a practice game - not posted" % feed_games)
		return
	if not feed_counts.is_empty():
		plog("score feed: game %d online counts: %d" % [feed_games, feed_counts.size()])
	_feed_put(["report", feed_games, _feed_report_json()])


func _feed_scores_json() -> String:
	var out := []
	for n in range(maxi(1, feed_players)):
		out.append(str(feed_scores[n]))
	return "[" + ",".join(out) + "]"


func _feed_time() -> String:
	var t := int(Time.get_unix_time_from_system())
	return str(t) if t > 1000000000 else "null"


# PAD-2137: a co-op game of 2 or more players is "cooperation", a teams game "team" (Stern's words)
static func feed_game_type(coop: int, players: int) -> String:
	if coop == 1 and players >= 2:
		return "cooperation"
	if coop == 2 and players >= 2:
		return "team"
	return "standard"


# PAD-2131: a competition game is "competition" (Stern's word), before co-op's words
func _feed_report_json() -> String:
	return _feed_online_json(('{"source":"PAD score feed","game":%s,"port":%s,"game_number":%d,"game_type":"%s",' +
		'"challenge":null,"time":%s,"players":%d,"scores":%s%s,"insider":null}') % [JSON.stringify(feed_title),
		JSON.stringify(feed_port), feed_games, ("competition" if cp_game else feed_game_type(co_game, maxi(1, feed_players))), _feed_time(),
		maxi(1, feed_players), _feed_scores_json(), nm_json()])


# PAD-2137: online co-op's fields after the report's own (jjp_feed.c feed_online_json): the campaign, team,
# machine and join key with a campaign, then the game's counts (with a campaign, or any count)
func _feed_online_json(o: String) -> String:
	if feed_campaign == "" and feed_counts.is_empty():
		return o
	o = o.substr(0, o.length() - 1)
	if feed_campaign != "":
		o += ',"campaign":%s,"team":%s,"machine":%s,"key":%s' % [JSON.stringify(feed_campaign),
			JSON.stringify(feed_team), JSON.stringify(feed_machine), JSON.stringify(feed_key)]
	var parts := PackedStringArray()
	for c in feed_counts:
		parts.append("%s:%d" % [JSON.stringify(c[0]), c[1]])
	return o + ',"counts":{' + ",".join(parts) + "}}"


# PAD-2137: add n to one of this game's online counts; only in a game, 8 counts a game -> the count now, or null
func feed_count(name: String, n: int):
	if feed_http == null or not feed_in_game or not co_count_name_ok(name):
		return null
	for c in feed_counts:
		if c[0] == name:
			c[1] += n
			return c[1]
	if feed_counts.size() < FEED_COUNTS_MAX:
		feed_counts.append([name, n])
		return n
	if not feed_counts_full_said:
		feed_counts_full_said = true
		plog('online co-op: count "%s" not kept - this game has 8 counts already' % name)
	return null


# PAD-2633: the names of our modes running now: a live event for each that started or ended since
func _feed_modes(names: Array) -> void:
	if not feed_in_game or not feed_live:
		return
	for n in feed_running.duplicate():
		if not names.has(n):
			feed_running.erase(n)
			_feed_live("mode_end", n)
	for n in names:
		if not feed_running.has(n):
			feed_running.append(n)
			_feed_live("mode_start", n)


# PAD-2750: a run of mode m ended: whose it was, whether it was won, and its points. It goes out before the run's
# mode_end, on a board or not, with a handicap or not. A practice game's runs are nobody's.
func _feed_result(m: Dictionary, won: bool) -> void:
	if feed_in_game and pr_game == null:
		_feed_live("mode_result", m["name"], clampi(int(m.get("run_player", 0)), 0, 3) + 1,
			',"won":%s,"points":%d' % ["true" if won else "false", maxi(0, int(m["total"]))])


# player: whose event it is, 0 for the player up
func _feed_live(event: String, mode := "", player := 0, run := "") -> void:
	if not feed_live:
		return
	if event == "score":
		feed_score_at = Time.get_ticks_msec()
	feed_sent = [feed_players, feed_scores.duplicate()]
	feed_seq += 1
	_feed_put(["live", event, ('{"source":"PAD score feed","event":"%s","seq":%d,"game":%s,"game_number":%d,' +
		'"ms":%d,"time":%s,"players":%d,"player":%d,"ball":%d,"scores":%s%s%s}') % [event, feed_seq,
		JSON.stringify(feed_title), feed_games, Time.get_ticks_msec(), _feed_time(), maxi(1, feed_players),
		player if player > 0 else maxi(1, feed_player), feed_ball, _feed_scores_json(), nm_json(),
		(',"mode":%s,"kind":"card"' % JSON.stringify(mode)) + run if event.begins_with("mode_") else ""]])


func _feed_put(item: Array) -> void:
	if feed_queue.size() >= 64:                  # full: the oldest live event makes room
		var at := -1
		for i in range(feed_queue.size()):
			if feed_queue[i][0] == "live":
				at = i
				break
		if at < 0 and item[0] == "live":
			return
		if at >= 0:
			feed_queue.remove_at(at)
	feed_queue.append(item)


func _feed_tick() -> void:
	if feed_in_game:
		_feed_read()
		# PAD-2633: against what was sent, so a score the half second held back goes out when it is over
		if feed_live and feed_sent != [feed_players, feed_scores] and Time.get_ticks_msec() - feed_score_at >= 500:
			_feed_live("score")
	if nm_http != null:
		nm_tick()      # PAD-2467
	if feed_busy:
		return
	var now := Time.get_ticks_msec()
	if feed_item == null:
		if feed_queue.is_empty():
			return
		var it: Array = feed_queue.pop_front()
		if it[0] == "live" and now < feed_hold_until:
			if it[1] == "game_start":
				nm_forget("the app cannot be reached")      # PAD-2467
			return
		feed_item = [it[0], it[1], it[2], 0]
		feed_retry_at = 0
	if now < feed_retry_at:
		return
	feed_http.timeout = 1.5 if feed_item[0] == "live" else 5.0
	var heads := PackedStringArray(["Content-Type: application/json", "User-Agent: PAD-score-feed"])
	if feed_item[0] == "live":
		heads.append("X-PAD-Names: 1")      # PAD-2467: the answer may carry the players' names
		if lv_hc_on:
			heads.append("X-PAD-Levels: 1")      # PAD-2690: ... and each one's handicap
		if chat != null:
			heads.append("X-PAD-Chat: 1")      # PAD-2580: ... and that chat's votes are on
	var err := feed_http.request(feed_url, heads, HTTPClient.METHOD_POST, feed_item[2])
	if err == OK:
		feed_busy = true
	else:
		_feed_done(-err, 0, PackedStringArray(), PackedByteArray())


func _feed_done(result: int, code: int, _headers, body) -> void:
	feed_busy = false
	var it = feed_item
	if it == null:
		return
	var ok: bool = result == HTTPRequest.RESULT_SUCCESS and code >= 200 and code < 300
	var why := "HTTP %d" % code if result == HTTPRequest.RESULT_SUCCESS else "no answer (result %d)" % result
	if it[0] == "live":
		feed_item = null
		if not ok:
			feed_hold_until = Time.get_ticks_msec() + 5000
			plog("score feed: a live event not taken - %s (the next ones wait 5 s)" % why)
		nm_answered(it[1], ok, code, body)      # PAD-2467
		if chat != null and ok:
			chat.live_answer(code, body)      # PAD-2580
		return
	it[3] += 1
	if ok:
		plog("score feed: game %d posted to %s (HTTP %d): %s" % [it[1], feed_url, code, it[2]])
		feed_item = null
	elif it[3] >= FEED_TRIES:
		plog("score feed: game %d not taken on try %d of %d - %s" % [it[1], it[3], FEED_TRIES, why])
		plog("score feed: game %d DROPPED after %d tries" % [it[1], FEED_TRIES])
		feed_item = null
	else:
		plog("score feed: game %d not taken on try %d of %d - %s" % [it[1], it[3], FEED_TRIES, why])
		feed_retry_at = Time.get_ticks_msec() + 10000


# PAD-2580: chat's vote (pad_chat.gd, staged with a scorefeed.cfg); it ticks by itself
var chat = null


func _chat_join() -> void:
	var src := here.path_join("pad_chat.gd")
	if not FileAccess.file_exists(src):
		return
	var s = load(src)
	if s == null or not s.can_instantiate():
		plog("chat: pad_chat.gd did not load - no votes")
		return
	chat = s.new()
	add_child(chat)
	chat.setup(self)


# ------------------------------------------------------------------ PAD-2467: the players' names
# Typed on the app's phone page.  The answer to a live event carries them ({"rev":N,"names":[..],"show":[..],
# "voice":"/names/voice/N/"}; 204: none are set), and each voice is a WAV fetched from the feed's own server at
# <voice><player>.  At each turn the player's name is on the screen for 3.5 s and spoken once.  As pad_mode_runtime.c
# (Spike 2 and 3) does it: an extra ball is not a new turn, a game whose start the app did not answer has no names,
# and player 1's turn waits up to 4 s for that answer.
const NM_TURN_MS := 4000
const NM_BAN_MS := 3500
var nm_http: HTTPRequest = null
var nm_rev := 0
var nm_names := []            # as typed, for the feed and the banner; "" for a player with none
var nm_levels := []           # PAD-2690: the handicap that comes with each name, -3 to 3; 0 none
var nm_path := ""             # "" until they are spoken
var nm_wavs := {}             # player -> AudioStreamWAV, or null: this one has none
var nm_getting := 0           # the player whose voice is being fetched
var nm_getting_rev := 0
var nm_get_at := 0            # not before: after a fetch that failed
var nm_start_at := 0          # the game_start still to be answered; 0: none
var nm_last := 0              # whose turn it was
var nm_turn_p := 0            # the turn being announced
var nm_turn_at := 0
var nm_shown := false
var nm_ban_at := 0
var nm_layer: CanvasLayer = null
var nm_box: Panel = null
var nm_who: Label = null
var nm_name: Label = null
var nm_player: AudioStreamPlayer = null


func _nm_join() -> void:
	nm_http = HTTPRequest.new()
	nm_http.use_threads = true
	nm_http.timeout = 5.0
	nm_http.body_size_limit = 400000      # 3 s of 16-bit mono at 22050 Hz is 132 KB
	add_child(nm_http)
	nm_http.request_completed.connect(_nm_got)
	plog("names: shown and spoken when the app has them")


func nm_forget(why: String) -> void:
	nm_start_at = 0
	nm_turn_p = 0
	if nm_rev != 0:
		plog("names: gone - %s" % why)
	nm_rev = 0
	nm_names = []
	nm_levels = []
	nm_path = ""
	nm_wavs = {}


func nm_game_start() -> void:
	nm_last = 0
	nm_turn_p = 0
	nm_start_at = maxi(1, Time.get_ticks_msec()) if nm_http != null else 0


# The app's answer to one live event
func nm_answered(event: String, ok: bool, code: int, body: PackedByteArray) -> void:
	if nm_http == null:
		return
	if not ok:
		if event == "game_start":
			nm_forget("the app did not answer when the game started")
		return
	if event == "game_start":
		nm_start_at = 0
	var got = nm_read(body) if code == 200 else null
	if got == null:
		nm_forget("the app has none set")
		return
	if got["rev"] == nm_rev and got["voice"] == nm_path:
		return
	if got["rev"] != nm_rev:
		nm_wavs = {}
	nm_rev = got["rev"]
	nm_names = got["names"]
	nm_levels = got["levels"] if lv_hc_on else []
	nm_path = got["voice"]
	nm_get_at = 0
	plog("names: %s (revision %d%s)" % [", ".join(nm_names.map(func(n): return '"%s"' % n)), nm_rev,
		", spoken" if nm_path != "" else ""])
	for i in range(nm_levels.size()):
		if nm_levels[i] != 0:
			plog("handicap: player %d (%s) at %+d, with the name" % [i + 1, nm_names[i], nm_levels[i]])


# PAD-2690: the handicap that came with the name of player index p (0 = player 1); 0 none, and the operator's holds.
# None while the start of this game has no answer: the names here may be the last game's.
func nm_level(p: int) -> int:
	return nm_levels[p] if lv_hc_on and nm_start_at == 0 and p >= 0 and p < nm_levels.size() else 0


# 1 to 4 whole numbers for the names, held to -3..3; anything else counts as 0
static func nm_read_levels(v, names: Array) -> Array:
	var out := []
	for i in range(names.size()):
		var n = v[i] if v is Array and i < v.size() else 0
		var whole: bool = n is int or (n is float and n == floorf(n))
		out.append(int(clampf(float(n), -3.0, 3.0)) if whole and names[i] != "" else 0)
	return out


# The answer's body -> {rev, names, voice}, or null: anything that is not one is no names at all
static func nm_read(body: PackedByteArray):
	if body.size() < 2 or body.size() > 1500:
		return null
	var j := JSON.new()
	if j.parse(body.get_string_from_utf8()) != OK or not (j.data is Dictionary):
		return null
	var d: Dictionary = j.data
	if not (d.get("rev") is float or d.get("rev") is int) or not (d.get("names") is Array) or int(d["rev"]) <= 0:
		return null
	var names := []
	var any := false
	for n in d["names"].slice(0, 4):
		var one: String = n.strip_edges().left(24) if n is String else ""
		names.append(one)
		any = any or one != ""
	if not any:
		return null
	var re := RegEx.new()
	re.compile("^/names/voice/[0-9]+/$")      # a path of the app's own, never another address
	var v = d.get("voice", "")
	return {"rev": int(d["rev"]), "names": names, "levels": nm_read_levels(d.get("levels"), names), "voice": v if v is String and re.search(v) != null else ""}


# ,"names":[..] for the players of this game; "" when none of them has a name
func nm_json() -> String:
	var out := PackedStringArray()
	var any := false
	for n in range(maxi(1, feed_players)):
		var one: String = nm_names[n] if n < nm_names.size() else ""
		out.append(JSON.stringify(one))
		any = any or one != ""
	return ',"names":[%s]' % ",".join(out) if any else ""


# The next voice still to be fetched, one at a time
func _nm_fetch(now: int) -> void:
	if nm_getting != 0 or nm_path == "" or now < nm_get_at:
		return
	for n in range(nm_names.size()):
		if nm_names[n] == "" or nm_wavs.has(n + 1):
			continue
		var host := feed_url.substr(7).split("/")[0]
		if nm_http.request("http://%s%s%d" % [host, nm_path, n + 1]) == OK:
			nm_getting = n + 1
			nm_getting_rev = nm_rev
		else:
			nm_get_at = now + 5000
		return


func _nm_got(result: int, code: int, _headers, body: PackedByteArray) -> void:
	var p := nm_getting
	nm_getting = 0
	if nm_getting_rev != nm_rev:
		return
	if result == HTTPRequest.RESULT_SUCCESS and code == 404:
		nm_wavs[p] = null
		return
	var w = nm_wave(body) if result == HTTPRequest.RESULT_SUCCESS and code == 200 else null
	if w == null:
		nm_get_at = Time.get_ticks_msec() + 5000
		plog("names: player %d's voice did not come (HTTP %d, result %d) - again in 5 s" % [p, code, result])
		return
	nm_wavs[p] = w
	plog("names: player %d's voice is here, %d ms" % [p, int(w.get_length() * 1000.0)])


# 16-bit mono sound at most 3 s long out of a WAV file's bytes, or null
static func nm_wave(b: PackedByteArray):
	if b.size() < 44 or b.slice(0, 4).get_string_from_ascii() != "RIFF" or b.slice(8, 12).get_string_from_ascii() != "WAVE":
		return null
	var at := 12
	var rate := 0
	while at + 8 <= b.size():
		var id := b.slice(at, at + 4).get_string_from_ascii()
		var size := b.decode_u32(at + 4)
		at += 8
		if id == "fmt " and at + 16 <= b.size():
			if b.decode_u16(at) != 1 or b.decode_u16(at + 2) != 1 or b.decode_u16(at + 14) != 16:
				return null
			rate = b.decode_u32(at + 4)
		elif id == "data":
			if rate < 8000 or rate > 48000:
				return null
			var end := mini(mini(at + size, b.size()), at + rate * 6)
			if end - at < 2:
				return null
			var w := AudioStreamWAV.new()
			w.format = AudioStreamWAV.FORMAT_16_BITS
			w.mix_rate = rate
			w.data = b.slice(at, at + ((end - at) & ~1))
			return w
		at += size + (size & 1)
	return null


func nm_turn(p: int) -> void:
	if nm_http == null or p == nm_last or p < 1 or p > 4:
		return
	nm_last = p
	nm_turn_p = p
	nm_turn_at = Time.get_ticks_msec()
	nm_shown = false


func nm_tick() -> void:
	var now := Time.get_ticks_msec()
	if nm_start_at != 0 and now - nm_start_at > NM_TURN_MS:
		nm_forget("the app did not answer when the game started")
	_nm_fetch(now)
	if nm_turn_p != 0 and now - nm_turn_at > NM_TURN_MS:
		nm_turn_p = 0
	if nm_turn_p != 0 and nm_start_at == 0:
		var p := nm_turn_p
		if p > nm_names.size() or nm_names[p - 1] == "":
			nm_turn_p = 0
		else:
			if not nm_shown:
				nm_shown = true
				_nm_banner(p, nm_names[p - 1])
				nm_ban_at = now
				plog("names: player %d's turn, %s" % [p, nm_names[p - 1]])
			var busy := ac_player != null and ac_player.playing      # not over a score being read out
			if nm_wavs.has(p) and not busy:
				nm_turn_p = 0
				if nm_wavs[p] != null:
					if nm_player == null:
						nm_player = AudioStreamPlayer.new()
						add_child(nm_player)
					nm_player.bus = mx_bus("voice")
					nm_player.stream = nm_wavs[p]
					nm_player.play()
					plog("names: player %d's name is spoken, %d ms after their turn came" % [p, now - nm_turn_at])
	if nm_ban_at != 0:
		var gone := now - nm_ban_at
		if gone >= NM_BAN_MS:
			nm_ban_at = 0
			nm_layer.visible = false
		else:
			nm_box.modulate.a = clampf(minf((gone + 15.0) / 200.0, (NM_BAN_MS - gone) / 400.0), 0.0, 1.0)


func _nm_label(y: float, h: float, w: float, rgba: String) -> Label:
	var l := Label.new()
	l.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	l.vertical_alignment = VERTICAL_ALIGNMENT_CENTER
	l.clip_text = true
	nm_box.add_child(l)
	_style(l, "", rgba, w, h, y, 0.34 if y == 0.04 else 0.58)
	return l


# "PLAYER 2" small above the name, over everything else the game shows.  Godot's own font: it has every accent
func _nm_banner(p: int, words: String) -> void:
	var view := _screen()
	var w := view.x * 0.5
	var h := view.y * 0.25
	if nm_layer == null:
		nm_layer = CanvasLayer.new()
		nm_layer.name = "PadNames"
		nm_layer.layer = 128
		get_tree().root.add_child(nm_layer)
		nm_box = Panel.new()
		nm_layer.add_child(nm_box)
		var sb := StyleBoxFlat.new()
		sb.bg_color = Color(0, 0, 0, 0.94)
		sb.border_color = colour("ffb000")
		sb.border_width_top = maxi(2, int(view.y * 0.007))
		sb.border_width_bottom = sb.border_width_top
		nm_box.add_theme_stylebox_override("panel", sb)
		nm_who = _nm_label(0.04, h, w, "ffb000")
		nm_name = _nm_label(0.36, h, w, "ffffff")
	nm_box.position = Vector2((view.x - w) / 2.0, view.y * 0.32)
	nm_box.size = Vector2(w, h)
	nm_who.text = "PLAYER %d" % p
	nm_name.text = words
	_fit(nm_who)
	_fit(nm_name)
	nm_layer.visible = true


# ------------------------------------------------------------------ PAD-2137: co-op play and teams
# As tools/jjp_emu/jjpmodes.c does it.  title.cfg coop = on | coop | teams puts a Co-op Play row on the settings page
# (Off, Co-op, Teams), latched at each game's start.  Co-op: every player is one team, the modes' progress is the
# team's.  Teams: players 1 and 3 against 2 and 4, each team with its own progress.  A banner of the team scores at
# each ball start, the result at the game's end, and co-op's best team score for 2, 3 and 4 players in
# user://pad_coop.scores.  A mode's online lines add to counts the score feed's report carries for online co-op.
const CO_RECORDS := "user://pad_coop.scores"
const CO_WHENS := ["start", "shot", "won", "end"]
var co_game := 0                 # this game's Co-op Play: 0 off, 1 co-op, 2 teams
var co_in_game := false
var co_scores := [0, 0, 0, 0]    # each player's score as last seen (the game empties its players before game_ended)
var co_players := 0
var co_last_side := -1
var co_best := [0, 0, 0, 0, 0]   # co-op's records, by players
var co_style := {}
var co_until := 0.0              # co-op's panel shows until then (0: not shown)
var co_text := ["", "", ""]


static func co_count_name_ok(n: String) -> bool:
	var re := RegEx.new()
	re.compile("^[A-Za-z0-9_.-]{1,23}$")
	return re.search(n) != null


# 0-based player -> side: co-op 1; teams 1 (players 1, 3) or 2 (players 2, 4); off: the player's own
static func co_side_of(coop: int, p: int) -> int:
	if coop == 1:
		return 1
	if coop == 2:
		return (p & 1) + 1
	return p + 1


func co_side(p: int) -> int:
	return co_side_of(co_game, p)


func co_see() -> void:
	var n: int = mini(4, _Game.players.size())
	for i in range(n):
		var v := int(_Game.players[i].data.score)
		if v > co_scores[i]:
			co_scores[i] = v
	co_players = maxi(co_players, n)


func co_team(side: int) -> int:
	var t := 0
	for i in range(4):
		if co_side(i) == side:
			t += co_scores[i]
	return t


func co_side_score(p: int) -> int:
	co_see()
	return co_team(co_side(p))


func co_who() -> String:
	if co_game == 0:
		return ""
	var p: int = _Game.current_player_index
	return (" - player %d, for the team" % (p + 1)) if co_game == 1 else (" - player %d, for team %d" % [p + 1, co_side(p)])


func co_ready() -> void:
	if not co_on:
		return
	if FileAccess.file_exists(CO_RECORDS):
		for raw in FileAccess.get_file_as_string(CO_RECORDS).split("\n"):
			var w := raw.strip_edges().split(" ", false)
			if w.size() == 2 and w[0].is_valid_int() and w[1].is_valid_int():
				var n := w[0].to_int()
				if n >= 2 and n <= 4 and w[1].to_int() > 0:
					co_best[n] = w[1].to_int()
	plog("co-op: Co-op Play %s (title.cfg default %s); records %s: 2 players %d, 3 players %d, 4 players %d" % [
		CO_NAMES[co], CO_NAMES[co_def], ProjectSettings.globalize_path(CO_RECORDS), co_best[2], co_best[3], co_best[4]])


# -> "" or why not; written to a temp file, then renamed over the old one
func co_save_records() -> String:
	var text := "# PAD co-op records: players, best team score\n"
	for n in range(2, 5):
		if co_best[n] > 0:
			text += "%d %d\n" % [n, co_best[n]]
	var tmp := CO_RECORDS + ".new"
	var f := FileAccess.open(tmp, FileAccess.WRITE)
	if f == null:
		return error_string(FileAccess.get_open_error())
	f.store_string(text)
	f.close()
	var err := DirAccess.rename_absolute(tmp, CO_RECORDS)
	return "" if err == OK else error_string(err)


func co_game_start() -> void:
	co_game = co if co_on and not cp_game else 0      # PAD-2131: none in a competition game
	co_scores = [0, 0, 0, 0]
	co_players = 0
	co_last_side = -1
	co_in_game = true
	co_until = 0.0
	if not co_on:
		return
	plog(["co-op: game start - Off: each player for themselves", "co-op: game start - Co-op: the players are one team",
		"co-op: game start - Teams: players 1 and 3 against 2 and 4"][co_game])


# a ball starts: in a teams game the side up's progress comes back (the other side's put by), then the banner
func co_ball_start() -> void:
	if co_game == 0:
		return
	co_see()
	var p: int = _Game.current_player_index
	var side := co_side(p)
	if co_game == 2 and co_last_side >= 0 and side != co_last_side:
		var got := PackedStringArray()
		for m in all:
			var also := []
			for a in m["start_also"]:
				also.append(a["got"])
			m["sides"][co_last_side] = {"hits": m["hits"], "runs_game": m["runs_game"], "ran_game": m["ran_game"],
				"ended_at": m["ended_at"], "also": also}
			var st = m["sides"].get(side)
			m["hits"] = st["hits"] if st != null else 0
			m["runs_game"] = st["runs_game"] if st != null else 0
			m["ran_game"] = st["ran_game"] if st != null else false
			m["ended_at"] = st["ended_at"] if st != null else 0.0
			for i in m["start_also"].size():
				m["start_also"][i]["got"] = st["also"][i] if st != null and i < st["also"].size() else 0
			got.append("%s %d" % [m["name"], m["hits"]])
		plog("teams: team %d up (player %d): its own progress toward the modes %s" % [side, p + 1, ", ".join(got)])
	co_last_side = side
	if co_players < 2:
		return
	var val := ("TEAM SCORE " + commas(co_team(1))) if co_game == 1 else \
		("TEAM 1 " + commas(co_team(1)) + "  TEAM 2 " + commas(co_team(2)))
	plog("co-op banner: %s (%d players, player %d up)" % [val, co_players, p + 1])
	co_show("CO-OP PLAY" if co_game == 1 else "TEAM PLAY", val, "", 4.0)


# the game is over: the result, and co-op's record
func co_game_end() -> void:
	if not co_in_game:
		return
	co_in_game = false
	if co_game == 0:
		return
	co_see()
	var n := co_players
	if co_game == 1:
		var t := co_team(1)
		var rec: bool = n >= 2 and n <= 4 and t > co_best[n]
		if rec:
			co_best[n] = t
			var why := co_save_records()
			if why != "":
				plog("co-op: record NOT saved (%s)" % why)
		plog("co-op: game over - %d players, team score %d%s (record %d)" % [n, t, ", a new record" if rec else "",
			co_best[n] if n >= 2 and n <= 4 else 0])
		if n >= 2:
			co_show("CO-OP %d PLAYERS" % n, commas(t), "NEW CO-OP RECORD" if rec else "", 10.0)
	else:
		var a := co_team(1)
		var b := co_team(2)
		plog("teams: game over - team 1 (players 1%s) %d, team 2 (players 2%s) %d: %s" % [", 3" if n >= 3 else "", a,
			", 4" if n >= 4 else "", b, "a tie" if a == b else ("team 1 wins" if a > b else "team 2 wins")])
		if n >= 2:
			co_show("A TIE" if a == b else ("TEAM 1 WINS" if a > b else "TEAM 2 WINS"),
				"TEAM 1 " + commas(a) + "  TEAM 2 " + commas(b), "", 10.0)
	cd_cards(n)      # PAD-2496: the awards wait for the result


func co_show(title: String, val: String, foot: String, secs: float) -> void:
	co_text = [title, val, foot]
	co_until = Time.get_ticks_msec() / 1000.0 + secs
	if not page_open:
		co_draw()


# our panel at the top, in title.cfg's fonts and colours
func co_draw() -> void:
	var cfg := co_style.duplicate()
	cfg["panel"] = "top"
	var at := _panel_box(cfg)
	labels["title"].text = co_text[0]
	labels["value"].text = co_text[1]
	labels["timer"].text = co_text[2]
	labels["timer"].set_meta("secs", -2)
	_fit(labels["title"])
	_fit(labels["value"])
	_fit(labels["timer"])
	_draw_lines(cfg, at[0], at[1], at[2], [])


# once a frame: the players' scores, and the panel's time
func co_tick() -> void:
	if co_in_game and co_game != 0:
		co_see()
	if co_until > 0.0 and Time.get_ticks_msec() / 1000.0 >= co_until:
		co_until = 0.0
		if not co_in_game and not cd_queue.is_empty():      # PAD-2496: the next award
			var c: Array = cd_queue.pop_front()
			co_show(c[0], c[1], c[2], CD_SHOW)
		elif not page_open:
			draw()      # a mode's panel again, or none


# ------------------------------------------------------------------ PAD-2496: awards, characters, the game's own save
# The awards at the end of a co-op or teams game, and the characters its players pick: tools/jjp_emu/mkjjpmodes.py says
# what title.cfg's awards, characters, character1 .. character8 and handicap_ball_save mean. character_buttons (left,
# right, pick) is the build's.
const CD_KEYS := ["points", "mode_points", "modes_won", "modes_started", "longest_ball"]
const CD_WORDS := ["MOST POINTS", "MOST CUSTOM MODE POINTS", "MOST MODES WON", "MOST MODES STARTED", "LONGEST BALL (SEC)"]
const CD_ON := ["points", "modes_won", "modes_started", "longest_ball"]
const CD_ABILITIES := ["none", "more_time", "fewer_shots", "double_points", "mode_save", "ball_save"]
const CD_USUAL := ["THE CLOCK | more_time | Modes last longer", "THE ACE | fewer_shots | Modes need fewer shots",
	"THE STAR | double_points | Modes score double", "THE GUARD | ball_save | Longer ball save"]
const CD_SHOW := 3.5
const CD_SECONDS := 20.0
const CD_SAVE := 10
var cd_awards := []              # [[key, words]]
var cd_chars := []               # [[name, ability, line]]
var cd_btn := ""                 # title.cfg's character_buttons
var cd_buttons := []             # the switches' names: left, right, pick
var cd_any := false              # characters, or a change to the game's own ball save
var cd_has := [-1, -1, -1, -1]   # each player's place in cd_chars, -1 none yet
var cd_counts := {}
var cd_queue := []               # the awards still to show
var cd_valid := 0.0              # when this ball first hit the playfield
var cd_saved := false            # this ball's own save has had its change


static func cd_tidy(v: String) -> String:
	return " ".join(v.replace("\t", " ").split(" ", false))


# awards = on | off | key[: words], ... -> [[key, words]]; null when it cannot be read
static func cd_parse_awards(v: String):
	var w := cd_tidy(v)
	var out := []
	if w.to_lower() in ["", "off", "no"]:
		return out
	if w.to_lower() in ["on", "yes"]:
		for k in CD_ON:
			out.append([k, CD_WORDS[CD_KEYS.find(k)]])
		return out
	for part in w.split(","):
		var at := part.find(":")
		var k := (part if at < 0 else part.left(at)).strip_edges().to_lower()
		var words := "" if at < 0 else part.substr(at + 1).strip_edges().to_upper()
		if not k in CD_KEYS:
			return null
		out.append([k, words.left(27) if words != "" else CD_WORDS[CD_KEYS.find(k)]])
	return out


# name | ability | line -> [name, ability, line]; null for none
static func cd_parse_character(v: String):
	var got := v.split("|")
	var name := cd_tidy(got[0])
	var ability := cd_tidy(got[1]).to_lower() if got.size() > 1 else ""
	if ability == "":
		ability = "none"
	if name == "" or not ability in CD_ABILITIES:
		return null
	return [name.to_upper(), ability, cd_tidy(got[2]) if got.size() > 2 else ""]


# what title.cfg asks for: both need its Co-op Play row
func cd_load(title: Dictionary) -> void:
	var aw = cd_parse_awards(str(title.get("awards", "")))
	if aw == null:
		plog("title.cfg awards = %s: not a list of awards; none" % title.get("awards"))
		aw = []
	var ch := []
	if str(title.get("characters", "")).strip_edges().to_lower() in ["on", "yes"]:
		for n in range(1, 9):
			var c = cd_parse_character(str(title.get("character%d" % n, "")))
			if c != null:
				ch.append(c)
		if ch.is_empty():
			for s in CD_USUAL:
				ch.append(cd_parse_character(s))
	if aw.size() + ch.size() > 0:
		plog("co-op: %d award(s), %d character(s)%s" % [aw.size(), ch.size(), "" if co_on else " - the co-op row is off, so none show"])
	cd_btn = str(title.get("character_buttons", ""))
	cd_awards = aw if co_on else []
	cd_chars = ch if co_on else []
	cd_any = not cd_chars.is_empty() or hc_save.any(func(x): return x != 0)
	cd_new_game()


func cd_ready() -> void:
	if cd_chars.is_empty():
		return
	cd_buttons = []
	for b in switches("title.cfg", "character_buttons", cd_btn):
		cd_buttons.append(str(_Switches.items[b].name))
	if cd_buttons.size() != 3:
		plog("characters: this game's buttons for the list are not known; nobody picks one")


# nobody has picked, nothing is counted, no award waits to show
func cd_new_game() -> void:
	cd_has = [-1, -1, -1, -1]
	cd_queue = []
	for k in CD_KEYS:
		cd_counts[k] = [0, 0, 0, 0]


# n more of an award's count for player index p (the longest ball: the longest)
func cd_count(key: String, p: int, n: int) -> void:
	if p < 0 or p > 3 or not cd_counts.has(key):
		return
	cd_counts[key][p] = maxi(cd_counts[key][p], n) if key == "longest_ball" else cd_counts[key][p] + n


# [who, how much, the one player's index or -1]; null when nobody has any
static func cd_won(of: Array):
	var best: int = of.max() if not of.is_empty() else 0
	if best <= 0:
		return null
	var who := PackedStringArray()
	var one := -1
	for i in of.size():
		if of[i] == best:
			who.append(str(i + 1))
			one = i
	if who.size() == of.size():
		return ["ALL PLAYERS", best, -1]
	return ["PLAYER " + who[0], best, one] if who.size() == 1 else ["PLAYERS " + "+".join(who), best, -1]


# the game is over: a card an award, shown after the result
func cd_cards(players: int) -> void:
	cd_queue = []
	var n := mini(4, players)
	if n < 2:
		return
	for a in cd_awards:
		var got = cd_won((co_scores if a[0] == "points" else cd_counts[a[0]]).slice(0, n))
		if got == null:
			plog("co-op: award %s: nobody has any" % a[1])
			continue
		var c = cd_of(got[2])
		plog("co-op: award %s: %s with %d%s" % [a[1], got[0], got[1], "" if c == null else " as " + c[0]])
		cd_queue.append([a[1], got[0], commas(got[1]) + ("" if c == null else "  " + c[0])])


# player index p's [name, ability, line], or null
func cd_of(p: int):
	return cd_chars[cd_has[p]] if p >= 0 and p < 4 and cd_has[p] >= 0 and cd_has[p] < cd_chars.size() else null


func cd_ability(p: int) -> String:
	var c = cd_of(p)
	return "none" if c == null else c[1]


# a mode's seconds, or its shots with count, with an ability: rounded, at least 1, 0 stays 0
static func cd_scale(n: int, ability: String, count := false) -> int:
	var pct := (75 if ability == "fewer_shots" else 100) if count else (125 if ability == "more_time" else 100)
	return n if n <= 0 or pct == 100 else maxi(1, (n * pct + 50) / 100)


# A player of a co-op or teams game picks a character at their first ball, while it waits to be launched. Launching it
# takes the one shown.
func cd_pick() -> void:
	if cd_chars.is_empty() or blocks == null:
		return
	if blocks.menu != null:
		if valid_seen and not blocks.menu.get("heads", []).is_empty():
			plog("characters: the ball is in play")
			blocks.menu_pick()
		return
	if co_game == 0 or valid_seen or cd_buttons.size() != 3 or video != null or not playing():
		return
	var p: int = _Game.current_player_index
	if p < 0 or p > 3 or cd_of(p) != null or _Game.players.size() < 2:
		return
	if all.any(func(m): return m["running"] and not m["carried"]):
		return
	var rows := range(cd_chars.size()).filter(func(i): return not i in cd_has)      # those nobody has yet
	if rows.is_empty():
		rows = range(cd_chars.size())
	var names := rows.map(func(i): return cd_chars[i][0])
	plog("characters: player %d picks from %s" % [p + 1, ", ".join(names)])
	blocks.list_open({"cfg": co_style}, "", names, SELECT_RGB, cd_buttons, CD_SECONDS, false, _cd_took.bind(p, rows),
		rows.map(func(i): return "PLAYER %d: %s" % [p + 1, cd_chars[i][2].to_upper() if cd_chars[i][2] != "" else "CHOOSE"]))


func _cd_took(at: int, p: int, rows: Array) -> void:
	cd_has[p] = rows[at]
	plog("characters: player %d is %s (%s)" % [p + 1, cd_of(p)[0], cd_of(p)[1]])


# The game's own ball save, longer or shorter by the player's level and character, once a ball: when it runs; or, where
# the game gives none, started 2 s into the ball.
func cd_own_save() -> void:
	if cd_saved or not playing() or pr_game != null:
		return
	if lv_hc_on and nm_start_at != 0 and Time.get_ticks_msec() - nm_start_at <= NM_TURN_MS:
		return      # PAD-2690: a player's name may bring their level
	var p: int = _Game.current_player_index
	var add: int = hc_save[level_of(p)[0] + 3] + (CD_SAVE if cd_ability(p) == "ball_save" else 0)
	if add == 0:
		cd_saved = valid_seen
		return
	var t = _trough()
	if t == null or (blocks != null and blocks.menu != null) or all.any(func(m): return m["running"] and m["ball_save"] > 0):
		return
	var left: float = maxf(0.0, t.ball_save_timer) if t.ball_save_active else 0.0
	if left <= 0.0 and (add < 0 or not valid_seen or now_ms() / 1000.0 - cd_valid < 2.0):
		return
	if not valid_seen and not cd_chars.is_empty() and co_game != 0:
		return      # a character still to be picked may change it
	cd_saved = true
	var to := maxf(0.0, left + add)
	if left <= 0.0:
		t.start_ball_save(to, true)
	elif to > 0.0:
		t.ball_save_timer = to
	else:
		t.disable_ball_save()
	plog("ball save: player %d's is %.1f s, the game's own %.1f s and %+d" % [p + 1, to, left, add])


# ---- online lines: online = <start|shot|won|end> <count> <n> [switch] -> [[when, count, n, switch or -1]]
func _online_read(fn: String, v: String) -> Array:
	var out := []
	for line in v.split("\n"):
		var w := line.strip_edges().split(" ", false)
		if w.is_empty():
			continue
		var when: int = CO_WHENS.find(w[0].to_lower())
		var bad := ""
		if w.size() < 3 or w.size() > 4:
			bad = "want online = <start|shot|won|end> <count> <n> [switch]"
		elif when < 0:
			bad = "when is start, shot, won or end"
		elif not co_count_name_ok(w[1]):
			bad = "a count's name is letters, digits, _ - ."
		elif not w[2].is_valid_int() or w[2].to_int() == 0:
			bad = "n is a whole number, not 0"
		elif w.size() == 4 and when != 1:
			bad = "only a shot line names a switch"
		elif out.size() >= 8:
			bad = "8 online lines a mode at most"
		if bad == "":
			var sw := -1
			if w.size() == 4:
				sw = find_switch(w[3])
				if sw < 0:
					plog("%s: online = %s: no switch %s; line ignored" % [fn, line.strip_edges(), w[3]])
					continue
			out.append([when, w[1], w[2].to_int(), sw])
		else:
			plog("%s: online = %s: %s; line ignored" % [fn, line.strip_edges(), bad])
	if not out.is_empty():
		plog("%s: %d online line(s)" % [fn, out.size()])
	return out


# a mode starts (0), scores a shot on sw (1), is won (2) or ends (3): its online lines for that add to the counts
func _online(m: Dictionary, when: int, sw) -> void:
	if m.get("online", []).is_empty() or feed_http == null:
		return
	for o in m["online"]:
		if o[0] != when or (when == 1 and o[3] >= 0 and o[3] != sw):
			continue
		var now = feed_count(o[1], o[2])
		if now != null:
			plog('"%s": online %s: %s %s%d (now %d)' % [m["name"], CO_WHENS[when], o[1], "+" if o[2] > 0 else "", o[2], now])

# ------------------------------------------------------------------ attract items (PAD-2136)
# tools/jjp_emu/jjp_attract.c is the reference; every runtime plays them the same way.  title.cfg:
#   attract_item = <picture or clip of the mode folder> [seconds]   (a picture 6 s, a clip to its end)
#   attract_item = text [seconds] <line>|<line>                      (up to 6 lines, 6 s)
#   attract_every = <seconds>                                        (the game's own attract between rounds, 60)
# Up to 16 items, a round of them in order, full screen on black over the game's attract.  A flipper
# button, the game leaving attract or the settings page takes the one up down.
const AT_MAX := 16
const AT_LINES := 6
const AT_LINE_CHARS := 63
var at_items := []          # [{kind: 0 picture / 1 clip / 2 text, file, lines, secs, tex, bad}]
var at_every := 60.0
var at_font := ""
var at_color := "ffffff"
var at_cur := -1
var at_in := false
var at_next := 0.0
var at_until := 0.0
var at_ended := false
var at_root: ColorRect = null
var at_layer: CanvasLayer = null
var at_left := -1
var at_right := -1


func at_setup(title: Dictionary) -> void:
	at_items = []
	var ev := str(title.get("attract_every", "")).strip_edges()
	at_every = 60.0 if ev == "" else clampf(float(to_int(ev)), 5.0, 3600.0)
	at_font = str(title.get("font_title", ""))
	at_color = str(title.get("title_color", "ffffff"))
	for raw in str(title.get("attract_item", "")).split("\n", false):
		var v := raw.strip_edges()
		if v == "":
			continue
		if at_items.size() >= AT_MAX:
			plog("title.cfg: more than %d attract_item lines; %s left out" % [AT_MAX, v])
			continue
		var sp := v.find(" ")
		var w := v if sp < 0 else v.substr(0, sp)
		var rest := "" if sp < 0 else v.substr(sp + 1).strip_edges()
		var it := {"kind": 0, "file": "", "lines": [], "secs": 0.0, "tex": null, "bad": false}
		if w == "text":
			it["kind"] = 2
			var sp2 := rest.find(" ")
			var first := rest if sp2 < 0 else rest.substr(0, sp2)
			var secs := 0
			if first.is_valid_int():
				secs = first.to_int()
				rest = "" if sp2 < 0 else rest.substr(sp2 + 1).strip_edges()
			it["secs"] = float(secs) if secs > 0 else 6.0
			for l in rest.split("|"):
				if it["lines"].size() < AT_LINES:
					it["lines"].append(l.strip_edges().left(AT_LINE_CHARS))
			if rest == "":
				plog("title.cfg: attract_item text with no words: left out")
				continue
		else:
			it["file"] = w
			it["kind"] = 1 if w.get_extension().to_lower() == "ogv" else 0
			it["secs"] = maxf(0.0, float(rest)) if rest != "" else 0.0
			if it["kind"] == 0 and it["secs"] <= 0.0:
				it["secs"] = 6.0
			if it["kind"] == 0:
				var img := Image.load_from_file(dir.path_join(w))
				if img == null:
					it["bad"] = true
					plog("attract item %d: picture %s could not be read (png or jpg); left out" % [at_items.size() + 1, w])
				else:
					it["tex"] = ImageTexture.create_from_image(img)
					plog("attract item %d: picture %s %dx%d" % [at_items.size() + 1, w, img.get_width(), img.get_height()])
			elif not FileAccess.file_exists(dir.path_join(w)):
				it["bad"] = true
				plog("attract item %d: no clip %s in the mode folder; left out" % [at_items.size() + 1, w])
		at_items.append(it)


func at_join() -> void:
	var f := _flipper_buttons()
	at_left = f[0]
	at_right = f[1]
	_Hw.sw_active.connect(_at_switch)
	plog("attract items: %d, a round every %d s of the game's attract%s" % [at_items.size(), int(at_every),
		"; a flipper button takes one down" if at_left >= 0 or at_right >= 0 else ""])


func _at_switch(sw) -> void:
	var n := int(sw)
	if at_cur >= 0 and n >= 0 and (n == at_left or n == at_right):
		at_stop("a flipper button")
		at_next = b_now() + at_every


func at_stop(why: String) -> void:
	if at_cur < 0:
		return
	plog("attract item %d down: %s" % [at_cur + 1, why])
	if at_root != null and is_instance_valid(at_root):
		at_root.queue_free()
	at_root = null
	at_cur = -1


func at_begin(i: int, t: float) -> bool:
	var it: Dictionary = at_items[i]
	if it["bad"]:
		return false
	if it.has("week"):       # PAD-2629
		it["lines"] = wk_card(it["week"])
		if it["lines"].is_empty():
			return false
	if at_layer == null:
		at_layer = CanvasLayer.new()
		at_layer.layer = 127                     # over the game's attract, as a mode's picture is
		add_child(at_layer)
	var size := _screen()
	at_root = ColorRect.new()
	at_root.color = Color.BLACK                  # the game's attract never shows through
	at_root.position = Vector2.ZERO
	at_root.size = get_viewport().get_visible_rect().size
	at_root.mouse_filter = Control.MOUSE_FILTER_IGNORE
	at_layer.add_child(at_root)
	at_ended = false
	if it["kind"] == 0:
		var tr := TextureRect.new()
		tr.texture = it["tex"]
		tr.expand_mode = TextureRect.EXPAND_IGNORE_SIZE
		tr.stretch_mode = TextureRect.STRETCH_KEEP_ASPECT_CENTERED
		tr.position = Vector2.ZERO
		tr.size = size
		at_root.add_child(tr)
	elif it["kind"] == 1:
		var v := VideoStreamTheora.new()
		v.file = dir.path_join(it["file"])
		var vp := VideoStreamPlayer.new()
		vp.name = "clip"
		vp.stream = v
		vp.expand = true
		vp.loop = false
		vp.volume_db = -80.0                     # silent
		vp.finished.connect(func(): at_ended = true)
		at_root.add_child(vp)
		vp.play()
		_place(vp, [0, 0, 100, 100], size, Vector2(16, 9))
	else:
		var n: int = it["lines"].size()
		var lh := size.y * 0.8 / maxf(3.0, float(n))
		var y := (size.y - lh * n) / 2.0
		var f := font(at_font)
		for k in n:
			var l := Label.new()
			l.text = it["lines"][k]
			l.position = Vector2(size.x * 0.06, y + k * lh + lh * 0.12)
			l.size = Vector2(size.x * 0.88, lh * 0.76)
			l.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
			l.vertical_alignment = VERTICAL_ALIGNMENT_CENTER
			l.clip_text = true        # else the label grows to its text, and _fit fits nothing
			if f != null:
				l.add_theme_font_override("font", f)
			l.add_theme_color_override("font_color", colour(at_color))
			l.set_meta("max", int(lh * 0.76 * 0.78))
			l.add_theme_font_size_override("font_size", int(lh * 0.76 * 0.78))
			at_root.add_child(l)
			_fit(l)
	at_cur = i
	at_until = t + (it["secs"] if it["secs"] > 0.0 else 600.0)     # a clip with no seconds: its end, at most 10 min
	plog("attract item %d up: %s for %s" % [i + 1, ("text card " + it["lines"][0]) if it["kind"] == 2 else it["file"],
		"its seconds" if it["secs"] > 0.0 else "its length"])
	return true


func at_tick() -> void:
	var t := b_now()
	if not _attract() or page_open:
		if at_cur >= 0:
			at_stop("the settings page opened" if page_open else "the game left attract")
		at_in = false
		return
	if not at_in:
		at_in = true
		at_next = t + at_every
	if at_cur >= 0:
		var it: Dictionary = at_items[at_cur]
		if it["kind"] == 1 and at_root != null:
			var vp = at_root.get_node_or_null("clip")
			var tex = vp.get_video_texture() if vp != null else null
			if tex != null and tex.get_width() > 0:
				_place(vp, [0, 0, 100, 100], at_root.size, Vector2(tex.get_width(), tex.get_height()))
		if t < at_until and not (it["kind"] == 1 and at_ended):
			return
		var nxt := at_cur + 1
		at_stop("its time" if not at_ended else "the clip ended")
		while nxt < at_items.size():
			if at_begin(nxt, t):
				return
			nxt += 1
		at_next = t + at_every
		return
	if t < at_next or co_until > 0.0 or st_up() or pr_open:      # PAD-2367: a score table or the menu is up; PAD-2137: co-op's result and records first
		return
	for i in at_items.size():
		if at_begin(i, t):
			return
	at_next = t + at_every

# ------------------------------------------------------------------ PAD-2466: photos of the high score players
# Taken on the app's phone page after a high score.  Between games the feed's own server is asked every 15 s which
# photos it has for this game (/champions); one is fetched, finished, at the size of the main screen and shown 7 s:
# the first soon after the game is over, a new one at once, then the next every 45 s.  A press, a game or a photo
# removed in the app takes it off, and none comes for 15 s after a press.  Kept in memory only.  An app without them,
# or none at all, is one line in the log and nothing on the screen.  As pad_mode_runtime.c (Spike 2 and 3) does it.
# The game's own high scores (Data.classic_scores) say who got one: the game puts the new score in at the end of the
# game with no name, and the name once it is entered - or one of its own if none is, and that is not sent.
const PH_LIST_MS := 15000
const PH_SHOW_MS := 7000
const PH_EVERY_MS := 45000
const PH_QUIET_MS := 15000
const PH_FADE_MS := 450
const PH_AHEAD_MS := 6000          # a picture is fetched this long before its turn
const PH_HOLD_MS := 600000         # a high score waits this long for the app
const PH_IDS := 64
var ph_http: HTTPRequest = null
var ph_base := ""                  # http://host:port
var ph_data = null                 # the game's Data autoload; null: its high scores are not read
var ph_app := false                # the app answered the last list
var ph_heard := false
var ph_rev := ""
var ph_ids := []
var ph_next := 0
var ph_what := ""                  # what is being asked: "list", "picture", "say"; "": nothing
var ph_want := ""                  # the picture asked for
var ph_bad := ""                   # one that could not be fetched: passed over once
var ph_tries := 0
var ph_retry_at := 0
var ph_list_at := 0                # the last list; 0: ask now
var ph_task := -1                  # the picture being unpacked, on a thread of its own
var ph_image: Image = null
var ph_id := ""                    # the photo that is ready
var ph_tex: Texture2D = null
var ph_attract_at := 0
var ph_due := 0
var ph_press_at := 0
var ph_show_at := 0                # 0: none on the screen
var ph_shows := 0
var ph_layer: CanvasLayer = null
var ph_root: ColorRect = null
var ph_rect: TextureRect = null
var ph_said := []                  # high scores to tell: [player, name, score, game number, ms]
var ph_was := []                   # the game's high scores before the game: [name, score]
var ph_told := []                  # this game's players whose high score is known
var ph_name := ""                  # the name being entered now
var ph_typed := true               # false: the game put one of its own there


func ph_join() -> void:
	if feed_http == null:
		return
	var rest := feed_url.substr(7)
	var cut := rest.find("/")
	if cut < 0 or rest.substr(cut) != "/scores":      # another program's server: it has no photos
		return
	ph_base = "http://" + rest.substr(0, cut)
	var d = get_node_or_null("/root/Data")
	if d != null and "classic_scores" in d and d.classic_scores is Dictionary and "all_modes" in _Modes and \
			_Modes.all_modes.has("high_score_entry"):
		ph_data = d
	ph_http = HTTPRequest.new()
	ph_http.use_threads = true
	ph_http.body_size_limit = 8 << 20
	add_child(ph_http)
	ph_http.request_completed.connect(_ph_got)
	_Hw.sw_active.connect(_ph_press)
	_Ev.game_started.connect(ph_game_start)
	plog("photos: a high score's photo is shown between games when the app has one (%s)" % (
		"the game's own high scores are read" if ph_data != null else
		"the phone asks for the initials: this game's high scores are not read"))


func _ph_press(_sw) -> void:
	ph_press_at = Time.get_ticks_msec()
	ph_off()


# The list's text -> [rev, [id, ..]], or null: it is no list
static func ph_read(text: String):
	var lines := text.replace("\r", "").split("\n")
	var head := lines[0].split(" ")
	if head.size() != 3 or head[0] != "PADPHOTOS1" or not head[2].is_valid_int():
		return null
	var ids := []
	for i in range(1, lines.size()):
		var one := lines[i]
		if one.length() == 12 and one.is_valid_hex_number() and ids.size() < PH_IDS:
			ids.append(one)
	return [head[1], ids]


# The high scores of *now* that were not in *was* and have a name, each with the player who has that score and is not
# in *told*: [[player, name, score], ..].  Both lists are [[name, score], ..].
static func ph_new(was: Array, now: Array, scores: Array, told: Array) -> Array:
	var old := was.duplicate()
	var out := []
	for e in now:
		if e in old:
			old.erase(e)
			continue
		if str(e[0]).strip_edges() == "":           # still being entered
			continue
		for n in scores.size():
			if int(scores[n]) == int(e[1]) and int(e[1]) > 0 and not (n + 1) in told and \
					not out.any(func(o): return o[0] == n + 1):
				out.append([n + 1, e[0], e[1]])
				break
	return out


# true if *now* is *was* with a letter more or one less, as a player enters a name
static func ph_step(was: String, now: String) -> bool:
	return now == "" or now == was or now == was.left(-1) or (now.length() == was.length() + 1 and now.begins_with(was))


func ph_table() -> Array:
	var out := []
	for k in ph_data.classic_scores:
		var e = ph_data.classic_scores[k]
		out.append([str(e.get("inits", "")), int(e.get("score", 0))])
	return out


func ph_game_start() -> void:
	ph_off()
	ph_told = []
	ph_name = ""
	ph_typed = true
	if ph_data != null:
		ph_was = ph_table()


# While the names are entered: each new one is kept to be told
func ph_watch() -> void:
	var hs = _Modes.get_node_or_null("high_score_entry")
	if hs == null:
		ph_name = ""
		return
	var typed := str(hs.get("initials"))
	if typed != ph_name:
		ph_typed = ph_step(ph_name, typed)
		ph_name = typed
	if pr_game != null:                              # PAD-2132: a practice game's scores do not count
		return
	var scores := []
	for p in _Game.players:
		scores.append(int(p.data.score))
	for e in ph_new(ph_was, ph_table(), scores, ph_told):
		ph_told.append(e[0])
		ph_was.append([e[1], e[2]])
		if e[1] != ph_name or not ph_typed:
			plog("photos: player %d entered no name - the high score is not told to the app" % e[0])
			continue
		ph_said.append([e[0], e[1], e[2], feed_games, Time.get_ticks_msec()])
		if ph_said.size() > 4:
			ph_said.pop_front()


# The game's attract mode and nothing else: no game, no initials being entered, no menu
func ph_attract() -> bool:
	return _attract() and not page_open and not pr_open and _Modes.has_node("attract") and \
		not _Modes.has_node("service_menu")


func ph_tick() -> void:
	var now := Time.get_ticks_msec()
	if game_on and ph_data != null:
		ph_watch()
	var attract := ph_attract()
	if not attract:
		ph_attract_at = 0
		ph_off()
	elif ph_attract_at == 0:
		ph_attract_at = maxi(1, now)
		ph_due = now                                 # the first one soon after the game is over
	if ph_task >= 0:
		if WorkerThreadPool.is_task_completed(ph_task):
			WorkerThreadPool.wait_for_task_completion(ph_task)
			ph_task = -1
			_ph_unpacked()
	elif ph_what == "" and now >= ph_retry_at:
		ph_ask(attract, now)
	if ph_show_at > 0:
		var gone := now - ph_show_at
		if gone >= PH_SHOW_MS:
			ph_off()
		else:
			ph_root.modulate.a = clampf(minf(gone, PH_SHOW_MS - gone) / float(PH_FADE_MS), 0.0, 1.0)
		return
	if ph_tex == null:
		return
	if ph_ids.is_empty() or ph_ids[ph_next] != ph_id or game_on:
		ph_free()
		return
	if not attract or now < ph_due or (ph_press_at > 0 and now - ph_press_at < PH_QUIET_MS):
		return
	if at_cur >= 0 or co_until > 0.0 or st_up():     # the owner's own picture, co-op's result or a score table first
		return
	ph_show(now)


func ph_show(now: int) -> void:
	if ph_layer == null:
		ph_layer = CanvasLayer.new()
		ph_layer.layer = 127                         # over the game's attract, as the attract items are
		add_child(ph_layer)
		ph_root = ColorRect.new()
		ph_root.color = Color.BLACK
		ph_root.mouse_filter = Control.MOUSE_FILTER_IGNORE
		ph_layer.add_child(ph_root)
		ph_rect = TextureRect.new()
		ph_rect.expand_mode = TextureRect.EXPAND_IGNORE_SIZE
		ph_rect.stretch_mode = TextureRect.STRETCH_KEEP_ASPECT_CENTERED
		ph_rect.mouse_filter = Control.MOUSE_FILTER_IGNORE
		ph_root.add_child(ph_rect)
	ph_root.size = _screen()                         # the main screen only: a second one goes on as it is
	ph_rect.size = ph_root.size
	ph_rect.texture = ph_tex
	ph_root.modulate.a = 0.0
	ph_layer.visible = true
	ph_show_at = maxi(1, now)
	ph_due = now + PH_EVERY_MS
	ph_shows += 1
	if ph_shows <= 20:
		plog("photos: %s is shown (%d of %d)" % [ph_id, ph_next + 1, ph_ids.size()])


# Off the screen now; the next photo's turn after this one's
func ph_off() -> void:
	if ph_show_at == 0:
		return
	ph_show_at = 0
	ph_layer.visible = false
	if not ph_ids.is_empty() and ph_ids[ph_next] == ph_id:
		ph_next = (ph_next + 1) % ph_ids.size()
	if ph_ids.is_empty() or ph_ids[ph_next] != ph_id:
		ph_free()


func ph_free() -> void:
	ph_tex = null
	ph_id = ""
	if ph_rect != null:
		ph_rect.texture = null


func ph_ask(attract: bool, now: int) -> void:
	while not ph_said.is_empty() and now - ph_said[0][4] > PH_HOLD_MS:
		ph_said.pop_front()
	var heads := PackedStringArray(["User-Agent: PAD-score-feed"])
	var url := ""
	var body := ""
	if ph_app and not ph_said.is_empty():
		var h: Array = ph_said[0]
		ph_what = "say"
		url = feed_url
		heads.append("Content-Type: application/json")
		body = ('{"source":"PAD score feed","v":1,"event":"high_score","game":%s,"game_number":%d,"player":%d,' +
			'"initials":%s,"score":%d}') % [JSON.stringify(feed_title), h[3], h[0], JSON.stringify(h[1]), h[2]]
	elif attract and (ph_list_at == 0 or now - ph_list_at >= PH_LIST_MS):
		ph_what = "list"
		url = "%s/champions?game=%s&scores=%s" % [ph_base, feed_title.uri_encode(), "table" if ph_data != null else "ask"]
	elif attract and not ph_ids.is_empty() and ph_tex == null and ph_due - now < PH_AHEAD_MS:
		if ph_ids[ph_next] == ph_bad:
			if ph_ids.size() < 2:
				return
			ph_next = (ph_next + 1) % ph_ids.size()
			ph_bad = ""
		ph_what = "picture"
		ph_want = ph_ids[ph_next]
		var size := _screen()
		url = "%s/champions/%s/%dx%d.jpg" % [ph_base, ph_want, clampi(int(size.x), 128, 1920), clampi(int(size.y), 32, 1080)]
	else:
		return
	ph_http.timeout = 20.0 if ph_what == "picture" else 6.0
	if ph_http.request(url, heads, HTTPClient.METHOD_POST if body != "" else HTTPClient.METHOD_GET, body) != OK:
		_ph_failed("it could not be asked")


func _ph_failed(why: String) -> void:
	var now := Time.get_ticks_msec()
	var what := ph_what
	ph_what = ""
	ph_retry_at = now + 3000
	if what == "list":
		ph_list_at = maxi(1, now)
		ph_retry_at = now + PH_LIST_MS
		if ph_app:
			plog("photos: none now - %s" % why)
		ph_app = false
		ph_heard = false
		ph_ids = []
		ph_next = 0
		ph_off()
		ph_free()
		return
	ph_tries += 1
	if ph_tries < 3:
		return
	ph_tries = 0
	if what == "picture":
		plog("photos: %s could not be fetched - %s" % [ph_want, why])
		ph_bad = ph_want
	else:
		plog("photos: a high score could not be sent - %s" % why)
		ph_said.pop_front()


func _ph_got(result: int, code: int, _headers, body: PackedByteArray) -> void:
	if result != HTTPRequest.RESULT_SUCCESS:
		_ph_failed("the app did not answer")
	elif ph_what == "say":
		if code < 200 or code > 299:
			_ph_failed("the app did not take it")
			return
		var h: Array = ph_said.pop_front()
		plog("photos: player %d's high score, %s, is told to the app" % [h[0], h[1]])
		ph_what = ""
		ph_tries = 0
	elif ph_what == "picture":
		if code != 200:
			if code == 404:                          # removed between the list and now
				ph_list_at = 0
				ph_tries = 0
			_ph_failed("it was removed" if code == 404 else "HTTP %d" % code)
			return
		ph_image = Image.new()
		ph_task = WorkerThreadPool.add_task(_ph_unpack.bind(ph_image, body))
	elif code != 200:
		_ph_failed("the app's phone page is off" if code == 404 else "the app gave no list")
	else:
		var got = ph_read(body.get_string_from_ascii())
		if got == null:
			_ph_failed("the answer is no list of photos")
			return
		ph_what = ""
		ph_list_at = maxi(1, Time.get_ticks_msec())
		ph_listed(got[0], got[1])


static func _ph_unpack(im: Image, body: PackedByteArray) -> void:
	im.load_jpg_from_buffer(body)


func _ph_unpacked() -> void:
	var im := ph_image
	ph_image = null
	if im.is_empty():
		_ph_failed("the picture could not be loaded")
		return
	ph_what = ""
	ph_tries = 0
	if ph_ids.is_empty() or ph_ids[ph_next] != ph_want:
		return
	ph_id = ph_want
	ph_tex = ImageTexture.create_from_image(im)


# The list as the app has it now
func ph_listed(rev: String, ids: Array) -> void:
	if not ph_app:
		plog("photos: the app has %d for this game; %s" % [ids.size(),
			"new high scores are told to it" if ph_data != null else "the phone asks for the initials"])
	ph_app = true
	if ph_heard and rev == ph_rev:
		return
	var fresh := -1
	if ph_heard:
		for k in ids.size():
			if not ids[k] in ph_ids:
				fresh = k
				break
	var at: String = ph_ids[ph_next] if not ph_ids.is_empty() else ""
	ph_ids = ids
	ph_rev = rev
	ph_heard = true
	ph_next = maxi(0, ids.find(at))
	if ph_id != "" and not ph_id in ids:
		plog("photos: %s was removed" % ph_id)
		ph_off()
		ph_free()
	if fresh >= 0:                                   # just taken: it is shown next, and soon
		ph_off()
		ph_next = fresh
		ph_due = Time.get_ticks_msec()
		plog("photos: a new one, %s" % ids[fresh])


# ---------------------------------------------------------------------------------------------- random clips (PAD-2135)
# Stern's random clips on a Godot game: one of the game's clips plays one of several at random, the game's own among
# them, and none again until all have played.  The app's Write puts the extras (converted to .ogv) in modes/clips/
# and modes/clips.cfg names them, a line a clip: its path in the project, then its files (TAB-separated).  The game
# keeps its clips in its pack and makes a VideoStreamPlayer for one with the clip's stream set; the player's stream becomes
# the pick as it joins the tree and again each time it is hidden.  A clip is known by its path's end, or by its file name (Extract puts the
# pack's videos in one folder).  tools/jjp_emu/padclips.h is the same for the C runtimes; the rules match it.
var clip_slots := []          # [{"tail", "name", "files": [abs], "left": [], "last", "last_ms"}]


func _clips_join() -> void:
	var p := dir.path_join("clips.cfg")
	if not FileAccess.file_exists(p):
		return
	var names := {}
	for raw in FileAccess.get_file_as_string(p).split("\n"):
		var ln: String = raw.strip_edges(false, true)
		if ln == "" or ln.begins_with("#"):
			continue
		var parts := ln.split("\t")
		var files := []
		for i in range(1, parts.size()):
			var f: String = dir.path_join("clips").path_join(parts[i])
			if parts[i] != "" and not "/" in parts[i] and FileAccess.file_exists(f):
				files.append(f)
			elif parts[i] != "":
				plog("random clips: %s is missing; left out" % f)
		if files.is_empty():
			continue
		var tail: String = "/" + parts[0].trim_prefix("/")
		var nm: String = tail.get_file().to_lower()
		names[nm] = names.get(nm, 0) + 1
		clip_slots.append({"tail": tail, "name": nm, "files": files, "left": [], "last": -1, "last_ms": -100000})
	for s in clip_slots:
		if names[s["name"]] > 1:
			s["name"] = ""                           # two clips of that name: by the path's end only
	plog("random clips: %d clip(s) play one of several (%s)" % [clip_slots.size(), p])
	if not clip_slots.is_empty():
		_clips_hook()


var clips_hooked := false


func _clips_hook() -> void:
	if not clips_hooked:
		clips_hooked = true
		get_tree().node_added.connect(_clip_node if host == "gdtoons" else _clip_live)


func _clip_pick(path: String) -> String:
	var mine := _th_clip(path)      # PAD-2497: the theme's own clip goes before the random ones
	if mine != "":
		return mine
	var low := path.to_lower()
	for s in clip_slots:
		if not (path.ends_with(s["tail"]) or (s["name"] != "" and low.get_file() == s["name"])):
			continue
		var t := Time.get_ticks_msec()
		var n: int = s["files"].size() + 1
		if s["last"] < 0 or t - s["last_ms"] > 1500:
			if s["left"].is_empty():
				s["left"] = range(n)
			var k: int = s["left"].pop_at(pad_rng.randi() % s["left"].size())
			plog("random clips: %s plays %s (%d of %d)" % [s["tail"].substr(1),
				"the game's own" if k == 0 else s["files"][k - 1].get_file(), k + 1, n])
			s["last"] = k
		s["last_ms"] = t
		return "" if s["last"] == 0 else s["files"][s["last"] - 1]
	return ""


func _clip_has(path: String) -> bool:
	if _th_names_clip(path):
		return true
	var low := path.to_lower()
	for s in clip_slots:
		if path.ends_with(s["tail"]) or (s["name"] != "" and low.get_file() == s["name"]):
			return true
	return false


# A player joins the tree once and is shown and hidden for each showing (Looney's attract clip joins once per
# boot), so the pick is made when it joins and again each time it is hidden.
func _clip_node(n: Node) -> void:
	if not n is VideoStreamPlayer or n.has_meta("pad_clip_src"):
		return
	var st = n.stream
	if not st is VideoStreamTheora or st.file == "" or st.file.begins_with(dir) or not _clip_has(st.file):
		return
	n.set_meta("pad_clip_src", st.file)
	_clip_set(n)
	n.visibility_changed.connect(_clip_again.bind(n))


# Barrels of Fun's games keep their players and set a clip's stream long after the player joined, so every player is
# looked at each frame: a stream the game has just set, or one it starts again, gets its pick (PAD-2358).
var clip_players := []


func _clip_live(n: Node) -> void:
	if n is VideoStreamPlayer and not n in clip_players:
		clip_players.append(n)


func _clip_tick() -> void:
	for i in range(clip_players.size() - 1, -1, -1):
		if not is_instance_valid(clip_players[i]):
			clip_players.remove_at(i)
			continue
		var n: VideoStreamPlayer = clip_players[i]
		if not n.is_inside_tree():
			continue
		var st = n.stream
		var at: float = n.stream_position if st != null and n.is_playing() else -1.0
		var again: bool = at >= 0.0 and at + 0.5 < float(n.get_meta("pad_clip_at", 0.0)) and not n.loop
		if at >= 0.0:
			n.set_meta("pad_clip_at", at)
		if n.has_meta("pad_clip_seen") and st == n.get_meta("pad_clip_seen") and not again:
			continue
		n.set_meta("pad_clip_seen", st)
		if not st is VideoStreamTheora or st.file == "":
			continue
		if not st.file.begins_with(dir):
			if not _clip_has(st.file):
				continue
			n.set_meta("pad_clip_src", st.file)
		elif not n.has_meta("pad_clip_src"):
			continue                # an attract item's or a mode's own clip
		_clip_set(n)
		n.set_meta("pad_clip_seen", n.stream)
		n.set_meta("pad_clip_at", 0.0)


func _clip_set(n: VideoStreamPlayer) -> void:
	var src: String = n.get_meta("pad_clip_src")
	var alt := _clip_pick(src)
	var want := alt if alt != "" else src
	var cur = n.stream
	if cur is VideoStreamTheora and cur.file == want:
		return
	var was := n.is_playing()
	var v := VideoStreamTheora.new()
	v.file = want
	n.stream = v
	if was:
		n.play()


func _clip_again(n: VideoStreamPlayer) -> void:
	if is_instance_valid(n) and n.is_inside_tree() and not n.is_visible_in_tree():
		_clip_set(n)


# ---------------------------------------------------------------------------------------------------- themes (PAD-2497)
# modes/themes.cfg and modes/themes/ (pinball_decryptor/plugins/mode_themes.py writes them): a second look for the
# game, picked on the settings page's Theme row and shown at once.  Theme 1 is the game as it was written.
#   Pictures: the game's own texture, wherever it is drawn, gets the theme's picture (RenderingServer.texture_replace on
#   the cached resource's RID); the same size, so nothing in the game moves.  Back to theme 1: the picture is read from
#   the pack again.  Done a few a frame, so a big theme never holds the game up.  The first TH_HOLD bytes of them stay
#   loaded; the rest are changed when the game itself loads them (looked for a few hundred a frame).
#   Clips: _clip_pick asks here first.  Look: a shader on every VideoStreamPlayer.  Music: MUSIC MODE is set with the
#   theme, and the operator may change it after.
const TH_ID := -100
const TH_BUDGET_US := 6000      # a frame's time for changing pictures
const TH_HOLD := 128 << 20      # bytes of pictures kept loaded for a theme
const TH_LOOK := 300      # pictures looked up a frame, past those
var th_names := []
var th := 1
var th_pics := {}      # theme -> {res path: file}
var th_clips := {}     # theme -> [[path end, file name, file]]
var th_music := {}     # theme -> music mode
var th_looks := {}     # theme -> ShaderMaterial
var th_held := {}      # res path -> [the game's texture (a WeakRef past TH_HOLD), file on it now]
var th_hold := 0       # bytes held so far
var th_due := []       # res paths still to change
var th_wait := []      # res paths changed when the game loads them
var th_at := 0
var th_bad := 0
var th_t0 := 0


func _themes_join() -> void:
	var p := dir.path_join("themes.cfg")
	if not FileAccess.file_exists(p):
		return
	for raw in FileAccess.get_file_as_string(p).split("\n"):
		var c := raw.strip_edges(false, true).split("\t")
		if c.size() < 3 or c[0].begins_with("#"):
			continue
		if c[0] == "names":
			th_names = Array(c[2].split("|"))
			continue
		var t := c[1].to_int()
		if c[0] == "music":
			th_music[t] = c[2].to_int()
			continue
		if c[0] == "dates":      # PAD-2577
			if c.size() > 3:
				cal_dates.append([t, c[2].to_int(), c[3].to_int()])
			continue
		var f := dir.path_join("themes").path_join(c[c.size() - 1])
		if "/" in c[c.size() - 1] or not FileAccess.file_exists(f):
			plog("themes: %s is missing; left out" % f)
		elif c[0] == "look":
			var sh := Shader.new()
			sh.code = FileAccess.get_file_as_string(f)
			var mat := ShaderMaterial.new()
			mat.shader = sh
			th_looks[t] = mat
		elif c[0] == "picture" and c.size() == 4:
			if not th_pics.has(t):
				th_pics[t] = {}
			th_pics[t]["res://" + c[2].trim_prefix("/")] = f
		elif c[0] == "clip" and c.size() == 4:
			if not th_clips.has(t):
				th_clips[t] = []
			th_clips[t].append(["/" + c[2].trim_prefix("/"), c[2].get_file().to_lower(), f])
	var got := {}
	if FileAccess.file_exists(settings_path):
		got = parse(FileAccess.get_file_as_string(settings_path))
	var v := str(got.get("theme", "")).strip_edges()
	th = v.to_int() if v.is_valid_int() and v.to_int() >= 1 and v.to_int() <= th_names.size() else 1
	_cal_start(got)      # PAD-2577
	var n := [0, 0]
	for t in th_pics:
		n[0] += th_pics[t].size()
	for t in th_clips:
		n[1] += th_clips[t].size()
	plog("themes: %s; %d picture(s), %d clip(s), %d look(s), %d with music; theme %d (%s) on" % [
		" / ".join(th_names), n[0], n[1], th_looks.size(), th_music.size(), th, th_names[th - 1] if th_names.size() >= th else "?"])
	if not th_clips.is_empty():
		_clips_hook()
	if not th_looks.is_empty():
		get_tree().node_added.connect(_th_node)
	_th_apply()


# PAD-2577: a theme with dates is worn on those days, every year, and the usual look comes back after. The same as
# tools/jjp_emu/padcalendar.h, which says how it goes (core/theme_dates.py is the reference).
var cal_dates := []      # [theme, from mmdd, to mmdd], the one worn first first
var cal_today := 0       # yyyymmdd as the game started, 0: a clock nobody set
var cal_on := 0          # the theme worn by date, 0 none
var cal_kept := 1        # the operator's own pick
var cal_music := 0       # the music mode it was worn with
var cal_auto := 0        # the music mode a theme set last
var cal_mkept := 1
var cal_skip := {}       # theme -> the day its run began, picked over
var cal_mskip := {}


func _cal_in_year(md: int, y: int) -> int:
	return 228 if md == 229 and (y % 4 != 0 or (y % 100 == 0 and y % 400 != 0)) else md


func cal_began(today: int, a: int, b: int) -> int:
	if today == 0:
		return 0
	var y := int(today / 10000.0)
	var md := today % 10000
	var f := _cal_in_year(a, y)
	var t := _cal_in_year(b, y)
	var at := 0
	if f <= t:
		at = y if md >= f and md <= t else 0
	else:
		at = y if md >= f else (y - 1 if md <= t else 0)
	return at * 10000 + _cal_in_year(a, at) if at > 0 else 0


func _cal_skips(text: String) -> Dictionary:
	var out := {}
	for one in text.split(",", false):
		var t := one.get_slice(":", 0).to_int()
		var day := one.get_slice(":", 1).to_int()
		var live := cal_today == 0
		for r in cal_dates:
			if r[0] == t and day > 0 and cal_began(cal_today, r[1], r[2]) == day:
				live = true
		if live and t > 0 and day > 0:      # those of dates that are over are let go
			out[t] = day
	return out


func _cal_over(skip: Dictionary) -> void:
	for r in cal_dates:
		var day := cal_began(cal_today, r[1], r[2])
		if day > 0:
			skip[r[0]] = day


func _cal_text(key: String, skip: Dictionary) -> String:
	var said := []
	var at := skip.keys()
	at.sort()
	for t in at:
		said.append("%d:%d" % [t, skip[t]])
	return "" if said.is_empty() else "%s = %s\n" % [key, ",".join(said)]


func _cal_start(got: Dictionary) -> void:
	cal_kept = th
	cal_mkept = snd_mode
	cal_dates = cal_dates.filter(func(r): return r[0] >= 2 and r[0] <= th_names.size())
	if cal_dates.is_empty():
		return
	var d := Time.get_datetime_dict_from_system()
	cal_today = int(d["year"]) * 10000 + int(d["month"]) * 100 + int(d["day"]) if int(d["year"]) >= QH_YEAR else 0
	cal_skip = _cal_skips(str(got.get("theme_skip", "")))
	cal_mskip = _cal_skips(str(got.get("music_skip", "")))
	if cal_today == 0:
		plog("themes by date: the machine's clock says %d, so it was never set: no theme is put on by date" % int(d["year"]))
		return
	for r in cal_dates:
		var day := cal_began(cal_today, r[1], r[2])
		if day == 0:
			continue
		if cal_skip.get(r[0], 0) == day:
			plog("themes by date: today is %d, in theme %d's dates, but the operator has picked since they began" % [cal_today, r[0]])
			continue
		cal_on = r[0]
		th = cal_on
		plog("themes by date: today is %d: theme %d is worn (the operator's pick, theme %d, is kept)" % [cal_today, th, cal_kept])
		if th_music.has(th) and snd_rows_on() and th_music[th] <= snd["names"].size() and not cal_mskip.has(th):
			snd_mode = th_music[th]
			cal_music = snd_mode
			cal_auto = snd_mode
			_snd_apply()
		return
	plog("themes by date: today is %d: no theme is put on by date" % cal_today)


# what the settings file says: the operator's picks, never what is worn only for its dates
func _cal_theme_text() -> String:
	var at := th
	var skip := cal_skip.duplicate()
	if cal_on > 0:
		if at == cal_on:
			at = cal_kept
		else:
			_cal_over(skip)
	return "theme = %d\n" % at + _cal_text("theme_skip", skip)


func _cal_music_text() -> String:
	var mode := snd_mode
	var skip := cal_mskip.duplicate()
	if cal_on > 0 and cal_music > 0 and th == cal_on:
		if mode == cal_music:
			mode = cal_mkept
		else:
			_cal_over(skip)
	return "musicmode = %d\n" % mode + _cal_text("music_skip", skip)


func th_rows_on() -> bool:
	return th_names.size() > 1


func th_put(t: int) -> void:
	if t == th:
		return
	th = t
	if th_music.has(t) and snd_rows_on() and th_music[t] <= snd["names"].size():
		snd_mode = th_music[t]
		cal_auto = snd_mode
		_snd_apply()
	elif cal_on > 0 and snd_rows_on() and snd_mode == cal_auto:      # PAD-2577: the dated theme's music goes with it
		snd_mode = cal_mkept
		_snd_apply()
	_th_apply()
	for n in get_tree().root.find_children("*", "VideoStreamPlayer", true, false):
		if n.has_meta("pad_clip_src"):      # what plays now changes too, a looping clip with it
			_clip_set(n)
			n.set_meta("pad_clip_seen", n.stream)
			n.set_meta("pad_clip_at", 0.0)
	plog("themes: theme %d (%s)" % [th, th_names[th - 1]])


func _th_apply() -> void:
	for n in get_tree().root.find_children("*", "VideoStreamPlayer", true, false):
		_th_node(n)
	var want: Dictionary = th_pics.get(th, {})
	th_due = []
	th_wait = []
	for res in want:
		if not th_held.has(res) or th_held[res][1] != want[res]:
			th_due.append(res)
	for res in th_held:
		if th_held[res][1] != "" and not want.has(res):
			th_due.append(res)
	th_bad = 0
	th_t0 = Time.get_ticks_msec()


# The game's texture of one picture while it is loaded, or null.
func _th_tex(res: String):
	var t = th_held[res][0] if th_held.has(res) else null
	return t.get_ref() if t is WeakRef else t


func _th_tick() -> void:
	var t0 := Time.get_ticks_usec()
	var want: Dictionary = th_pics.get(th, {})
	if th_due.is_empty():      # the ones the game loads when it needs them
		for _i in mini(TH_LOOK, th_wait.size()):
			th_at = (th_at + 1) % th_wait.size()
			var w: String = th_wait[th_at]
			if ResourceLoader.has_cached(w) and _th_tex(w) == null:
				th_held.erase(w)
				_th_picture(w, want.get(w, ""))
				if Time.get_ticks_usec() - t0 > TH_BUDGET_US:
					return
		return
	while not th_due.is_empty() and Time.get_ticks_usec() - t0 < TH_BUDGET_US:
		var res: String = th_due.pop_back()
		if th_hold >= TH_HOLD and _th_tex(res) == null and not ResourceLoader.has_cached(res):
			th_held.erase(res)
			if want.has(res):
				th_wait.append(res)
			continue
		_th_picture(res, want.get(res, ""))
		if want.has(res) and th_held.has(res) and th_held[res][0] is WeakRef:
			th_wait.append(res)
	if th_due.is_empty():
		plog("themes: theme %d's pictures are on (%d in the theme, %d wait for the game, %d could not be) in %d ms" % [
			th, want.size(), th_wait.size(), th_bad, Time.get_ticks_msec() - th_t0])


func _th_picture(res: String, file: String) -> void:
	if _th_tex(res) == null:
		var tex = ResourceLoader.load(res) if ResourceLoader.exists(res) else null
		if not tex is Texture2D:
			th_bad += 1
			plog("themes: this game has no picture %s; left alone" % res)
			return
		var bytes: int = tex.get_width() * tex.get_height() * 16 / 3
		if th_hold < TH_HOLD:
			th_hold += bytes
			th_held[res] = [tex, ""]
		else:
			th_held[res] = [weakref(tex), ""]
	var img: Image = null
	if file != "":
		img = Image.load_from_file(file)
	else:
		var own = ResourceLoader.load(res, "", ResourceLoader.CACHE_MODE_IGNORE)
		if own is Texture2D:
			img = own.get_image()
	var old: Texture2D = _th_tex(res)
	if img == null or img.is_empty():
		th_bad += 1
		plog("themes: %s could not be read; %s stays as it is" % [file if file != "" else res, res])
		return
	if img.is_compressed():
		img.decompress()
	img.convert(Image.FORMAT_RGBA8)
	if img.get_width() != old.get_width() or img.get_height() != old.get_height():
		img.resize(old.get_width(), old.get_height(), Image.INTERPOLATE_LANCZOS)
	img.generate_mipmaps()
	RenderingServer.texture_replace(old.get_rid(), RenderingServer.texture_2d_create(img))
	th_held[res][1] = file


# The look of the theme on, over one clip player.  A player the game gave a material of its own is left alone.
func _th_node(n: Node) -> void:
	if not n is VideoStreamPlayer or th_looks.is_empty():
		return
	var mat = th_looks.get(th)
	if n.material == null or n.material in th_looks.values():
		n.material = mat
	elif not n.has_meta("pad_look_said"):
		n.set_meta("pad_look_said", true)
		plog("themes: %s has a material of the game's own; it keeps its colors" % n.get_path())


func _th_clip(path: String) -> String:
	for c in th_clips.get(th, []):
		if path.ends_with(c[0]):
			return c[2]
	var low := path.get_file().to_lower()
	for c in th_clips.get(th, []):
		if low == c[1]:
			return c[2]
	return ""


func _th_names_clip(path: String) -> bool:
	var low := path.get_file().to_lower()
	for t in th_clips:
		for c in th_clips[t]:
			if low == c[1]:
				return true
	return false


# ------------------------------------------------------------------ music modes and sounds (PAD-2134)
# The Audio tab's music modes and sound options: modes/sounds.cfg and modes/sounds/ (the grammar is in
# tools/jjp_emu/MODES.md, "Music modes and sounds"; padmodes_proc.py parse_sounds is the same reader).  A game sound
# is known by its res:// path's end.  The game's effects live in Audio.sfx (a stream a key): a music mode puts ours
# in the key's place (several in turn or at random: an AudioStreamRandomizer, sequential or never the same twice),
# and the game's own back when the mode changes.  Voice lines and music the game loads as it plays them: when its
# voice or music player starts a sound that has one of ours in the music mode now, ours plays on that player in its
# place, at the player's volume moved by the mode's loudness.  Effects get the loudness in their samples.  Shots and
# the flipper buttons in attract play ours on a player of our own.  Files: wav (and mp3); ogg where the engine can
# load it from a file (4.2 on; Looney Tunes' 4.1 cannot).
const SND_MAX := 8
const SND_DB := 12
const SND_LAST := 5
const SND_SCALE_MAX := 4000000      # bytes: an effect longer than this keeps its level (the loop is GDScript's)
var snd := {}                 # the parsed sounds.cfg; {} when there is none
var snd_mode := 1
var snd_loud := [0, 0, 0, 0, 0, 0, 0, 0, 0]
var snd_sfx0 := {}            # Audio.sfx key -> the game's own stream, for the keys the cfg changes
var snd_bags := {}            # tag -> the last pick
var snd_songs := []           # the jukebox's last picks
var snd_cache := {}           # "file|dB" -> stream
var snd_shots := {}           # switch number -> [[file, game mode name or ""]]
var snd_flips := []
var snd_att_k := 0
var snd_att_t := -1000000.0
var snd_voice := {"seen": null, "pos": 0.0, "ours": null, "db0": 0.0}
var snd_music := {"seen": null, "pos": 0.0, "ours": null, "db0": 0.0, "file": "", "mode": 1}


static func snd_parse(text: String) -> Dictionary:
	var out := {"names": [], "set": {}, "turn": {}, "random": {}, "mturn": {}, "mrandom": {}, "shot": [],
		"attract": [], "agap": 0, "jpool": {}, "jsong": []}
	for raw in text.split("\n"):
		var ln: String = raw.strip_edges(false, true)
		if ln.strip_edges() == "" or ln.strip_edges().begins_with("#"):
			continue
		var f := ln.split("\t")
		var k: String = f[0]
		var n := f.size()
		if k == "modes" and n >= 3 and f[1].is_valid_int():
			var names := Array(f[2].split("|"))
			out["names"] = names.slice(0, mini(mini(f[1].to_int(), names.size()), SND_MAX))
		elif k == "set" and n >= 4 and f[1].is_valid_int():
			out["set"]["%d\t%s" % [f[1].to_int(), f[2]]] = f[3]
		elif k == "turn" and n >= 3:
			out["turn"][f[1]] = Array(f.slice(2))
		elif k == "random" and n >= 2:
			out["random"][f[1]] = true
		elif k == "mturn" and n >= 4 and f[1].is_valid_int():
			out["mturn"]["%d\t%s" % [f[1].to_int(), f[2]]] = Array(f.slice(3))
		elif k == "mrandom" and n >= 3 and f[1].is_valid_int():
			out["mrandom"]["%d\t%s" % [f[1].to_int(), f[2]]] = true
		elif k == "shot" and n >= 3:
			out["shot"].append([f[1], f[2], f[3] if n > 3 else ""])
		elif k == "attract" and n >= 2:
			out["attract"].append(f[1])
		elif k == "agap" and n >= 2 and f[1].is_valid_int():
			out["agap"] = f[1].to_int()
		elif k == "jpool" and n >= 3:
			out["jpool"][f[1]] = Array(f.slice(2))
		elif k == "jsong" and n >= 4 and f[2].is_valid_int():
			out["jsong"].append([f[1], clampi(f[2].to_int(), 1, 3), f[3]])
	return out


# the game's sound at path is the cfg's key: the key is the path's end, case ignored
static func snd_matches(key: String, path: String) -> bool:
	var k := key.replace("\\", "/").trim_prefix("/").trim_suffix("/").to_lower()
	var p := path.replace("\\", "/").to_lower()
	return k != "" and (p == k or p.ends_with("/" + k))


var snd_topper := {"ours": null, "seen": null, "pos": 0.0, "db0": 0.0}      # PAD-2358
var snd_flip_t := 0.0         # when a flipper last asked for an attract sound
var ls = null                 # PAD-2358: the light shows (lightshow.gd), when modes/lights.show has any


func _lights_join() -> void:
	var p := dir.path_join("lights.show")
	if not FileAccess.file_exists(p) or FileAccess.file_exists(dir.path_join("off")):
		return
	var s = load(here.path_join("lightshow.gd"))
	if s == null:
		plog("light shows: lightshow.gd did not load")
		return
	ls = s.new()
	if not ls.join(self, p):
		ls = null


# PAD-2358: Barrels of Fun's coil calls, for a video mode to hold: its board object sends each one at once (no queue to
# take them from, as Looney's Warden has) and reads its ports on a thread, so the Coils script is what is swapped. *vm*
# is asked first (pad_video.gd coil_ask); without one every call goes to the game's own.  A call the game makes on the
# board itself passes by (Dune's sand trap and pain box: its port lets no video mode start there).
const VM_COILS := {"pulse": "_num", "hold": "_num, _time = 1.0", "endless_hold": "_num", "manual_enable": "_num",
	"turn_on": "_num", "enable_slings": "", "turn_off": "_num", "release_hold": "_num", "manual_disable": "_num",
	"disable_coil": "_num", "disable_slings": "", "fire_magnet": "_number",
	"fire": "_coil, _profile = \"default\", _delay = 0",      # Bon Jovi (PAD-2516)
	"pulse_ms": "_num, _ms", "pulse_ms_pwm": "_num, _ms, _pwm", "pulse_with_settings": "_num", "pulse_and_hold": "_num",
	"pulse_and_hold_indef": "_num", "timed_pulse_hold": "_num, _time = 1.0", "dangerous_hold": "_num, _pwm = 50"}      # Looney Tunes (PAD-2488)
const VM_COILS_3 := {"hold": "_num, _time = 1.0, _pwm = 80"}      # Looney Tunes' takes a power too


func vm_hook_coils(vm) -> bool:
	if not coils_hook():
		return false
	_Coils.set("_pad_vm", vm)
	return true


# our script in the place of the game's Coils, once: it asks the quiet hours (qh_coil), then a video mode or a held ball
func coils_hook() -> bool:
	if "_pad_vm" in _Coils:
		return true
	var base = _Coils.get_script()
	var have := {}
	for mt in base.get_script_method_list():
		if not have.has(mt["name"]):
			have[mt["name"]] = mt["args"].size()
	var src: String = "extends \"%s\"\n\nvar _pad_vm = null\nvar _pad_quiet = null\n" % str(base.resource_path)
	for f in VM_COILS:
		if have.has(f):
			var sig: String = VM_COILS[f]
			if VM_COILS_3.has(f) and have[f] == 3:
				sig = VM_COILS_3[f]
			var args: String = ", ".join(Array(sig.split(", ")).map(func(a): return a.get_slice(" = ", 0)))
			src += "\nfunc %s(%s)%s:\n" % [f, sig, " -> void" if f in ["fire_magnet", "fire"] else ""]
			if args != "" and not f in QH_LETS_GO:
				src += "\tif _pad_quiet != null and _pad_quiet.qh_coil(%s):\n\t\treturn\n" % args.get_slice(", ", 0)
			src += "\tif _pad_vm != null and _pad_vm.coil_ask(\"%s\", [%s]):\n\t\treturn\n\tsuper(%s)\n" % [f, args, args]
	var s := GDScript.new()
	s.source_code = src
	var err := s.reload()
	if err != OK:
		plog("the game's Coils cannot be held (%s)" % error_string(err))
		return false
	var keep := {}
	for q in _Coils.get_property_list():
		if q["usage"] & PROPERTY_USAGE_SCRIPT_VARIABLE:
			keep[q["name"]] = _Coils.get(q["name"])
	_Coils.set_script(s)
	for n in keep:
		_Coils.set(n, keep[n])
	plog("%s's coil calls can be held (%d values kept)" % [base.resource_path, keep.size()])
	return true


func _snd_join() -> void:
	var p := dir.path_join("sounds.cfg")
	if not FileAccess.file_exists(p):
		return
	snd = snd_parse(FileAccess.get_file_as_string(p))
	var bad := {}
	var full := func(f: String) -> String:
		var x: String = dir.path_join("sounds").path_join(f)
		if f != "" and not "/" in f and FileAccess.file_exists(x):
			return x
		bad[f] = true
		return ""
	for k in snd["set"].keys():
		snd["set"][k] = full.call(snd["set"][k])
		if snd["set"][k] == "":
			snd["set"].erase(k)
	for kind in ["turn", "mturn", "jpool"]:
		for k in snd[kind].keys():
			if kind == "jpool":
				continue
			var fs := []
			for f in snd[kind][k]:
				var x: String = full.call(f)
				if x != "":
					fs.append(x)
			if fs.is_empty():
				snd[kind].erase(k)
			else:
				snd[kind][k] = fs
	var shots := []
	for s in snd["shot"]:
		var x: String = full.call(s[1])
		if x != "":
			shots.append([s[0], x, s[2]])
	snd["shot"] = shots
	var at := []
	for f in snd["attract"]:
		var x: String = full.call(f)
		if x != "":
			at.append(x)
	snd["attract"] = at
	var songs := []
	for s in snd["jsong"]:
		var x: String = full.call(s[2])
		if x != "":
			songs.append([s[0], s[1], x])
	snd["jsong"] = songs
	for f in bad:
		plog("sounds: %s is missing; left out" % dir.path_join("sounds").path_join(f))
	plog("sounds: %d music mode(s) (%s), %d sound(s) changed by a mode, %d in turn, %d shot sound(s), %d flipper sound(s) in attract, %d jukebox song(s) (%s)" % [
		snd["names"].size(), " / ".join(snd["names"]) if not snd["names"].is_empty() else "the game's own",
		snd["set"].size(), snd["turn"].size() + snd["mturn"].size(), snd["shot"].size(), snd["attract"].size(),
		snd["jsong"].size(), p])
	if snd_rows_on():
		var got := {}
		if FileAccess.file_exists(settings_path):
			got = parse(FileAccess.get_file_as_string(settings_path))
		var v := str(got.get("musicmode", "")).strip_edges()
		snd_mode = v.to_int() if v.is_valid_int() and v.to_int() >= 1 and v.to_int() <= snd["names"].size() else 1
		var louds := []
		for m in range(1, snd["names"].size() + 1):
			var l := str(got.get("mloud%d" % m, "")).strip_edges()
			snd_loud[m] = l.to_int() if l.is_valid_int() and absi(l.to_int()) <= SND_DB else 0
			louds.append("%+d" % snd_loud[m])
		plog("sounds: music mode %d (%s), loudness %s (%s)" % [snd_mode, snd["names"][snd_mode - 1], " ".join(louds),
			ProjectSettings.globalize_path(settings_path) if not got.is_empty() else "nothing saved"])
	for k in _Audio.sfx:
		var s = _Audio.sfx[k]
		if s is Resource and s.resource_path != "" and _snd_wanted(s.resource_path):
			snd_sfx0[k] = s
	plog("sounds: %d of the game's effects have music modes or sound options" % snd_sfx0.size())
	_snd_apply()
	var by := {}
	for n in _Switches.items:
		by[str(_Switches.items[n].name).to_lower()] = n
	for s in snd["shot"]:
		var nm: String = str(s[0]).to_lower()
		if not by.has(nm):
			plog("sounds: this game has no switch %s; its shot sound is left out" % s[0])
			continue
		if not snd_shots.has(by[nm]):
			snd_shots[by[nm]] = []
		snd_shots[by[nm]].append([s[1], str(s[2]).to_lower()])
	if not snd["attract"].is_empty():
		for n in _flipper_buttons():
			if n >= 0:
				snd_flips.append(n)
	if not snd_shots.is_empty() or not snd_flips.is_empty():
		_Hw.sw_active.connect(_snd_switch)
	plog("sounds: %d switch(es) play shot sounds; flipper sounds in attract on %d button(s)" % [snd_shots.size(),
		snd_flips.size()])


func snd_rows_on() -> bool:
	return not snd.is_empty() and snd["names"].size() > 1


func _snd_wanted(path: String) -> bool:
	var keys := []
	for k in snd["set"]:
		keys.append(k.get_slice("\t", 1))
	for k in snd["mturn"]:
		keys.append(k.get_slice("\t", 1))
	keys.append_array(snd["turn"].keys())
	for p in snd["jpool"]:
		keys.append_array(snd["jpool"][p])
	for k in keys:
		if snd_matches(k, path):
			return true
	return false


func _snd_turn(tag: String, n: int, at_random: bool) -> int:
	var last: int = snd_bags.get(tag, -1)
	var k: int
	if not at_random or n < 2:
		k = (last + 1) % n
	elif last < 0:
		k = pad_rng.randi() % n
	else:
		k = pad_rng.randi() % (n - 1)
		if k >= last:
			k += 1
	snd_bags[tag] = k
	return k


# the next jukebox song's index, by weight (3 Common, 2 Normal, 1 Rare), none of the last five
func _snd_song(songs: Array) -> int:
	var keep := mini(SND_LAST, songs.size() - 1)
	var recent: Array = snd_songs.slice(maxi(0, snd_songs.size() - keep)) if keep > 0 else []
	var cand := []
	var tot := 0
	for i in songs.size():
		if not i in recent:
			cand.append(i)
			tot += int(songs[i][1])
	var r := pad_rng.randi() % maxi(1, tot)
	for i in cand:
		r -= int(songs[i][1])
		if r < 0:
			return i
	return cand[-1]


# [file of ours or "" for the game's own, what it is, the choices (files, "" = the game's own), how they are picked]
# for the game's sound at path in the music mode now: a jukebox mark, the mode's own turn list, the mode's file,
# the turn list of every mode.  pick: the choice made now (voice and music); else the list (an effect's slot)
func _snd_rule(path: String) -> Array:
	for pool in snd["jpool"]:
		var songs := []
		for s in snd["jsong"]:
			if s[0] == pool:
				songs.append(s)
		var hit := false
		for k in snd["jpool"][pool]:
			hit = hit or snd_matches(k, path)
		if hit and not songs.is_empty():
			return ["jukebox song", songs]
	var base := ""
	for k in snd["set"]:
		if k.get_slice("\t", 0).to_int() == snd_mode and snd_matches(k.get_slice("\t", 1), path):
			base = snd["set"][k]
			break
	for k in snd["mturn"]:
		if k.get_slice("\t", 0).to_int() == snd_mode and snd_matches(k.get_slice("\t", 1), path):
			var r: bool = snd["mrandom"].has(k)
			return ["at random" if r else "in turn", [base] + snd["mturn"][k], r, k]
	if base != "":
		return ["the mode's sound", [base], false, ""]
	for k in snd["turn"]:
		if snd_matches(k, path):
			var r: bool = snd["random"].has(k)
			return ["at random" if r else "in turn", [""] + snd["turn"][k], r, k]
	return []


func snd_pick(path: String) -> Array:
	var rule := _snd_rule(path)
	if rule.is_empty():
		return ["", ""]
	if rule[0] == "jukebox song":
		var i := _snd_song(rule[1])
		snd_songs.append(i)
		snd_songs = snd_songs.slice(maxi(0, snd_songs.size() - SND_LAST))
		return [rule[1][i][2], rule[0]]
	var files: Array = rule[1]
	var k := 0 if files.size() == 1 else _snd_turn("%d\t%s" % [snd_mode, rule[3]], files.size(), rule[2])
	return [files[k], rule[0]]


func snd_db() -> float:
	return float(snd_loud[snd_mode])


# a file of ours as a stream, its samples moved by db (effects; 16-bit wav only)
func _snd_stream(full: String, db := 0.0):
	var ck := "%s|%d" % [full, int(db)]
	if snd_cache.has(ck):
		return snd_cache[ck]
	var ext := full.get_extension().to_lower()
	var st = null
	if ext == "wav":
		st = _wav(full)
		if st != null and db != 0.0 and st.format == AudioStreamWAV.FORMAT_16_BITS:
			if st.data.size() > SND_SCALE_MAX:
				plog("sounds: %s is too long to move its level here; it plays as written" % full.get_file())
			else:
				var g := pow(10.0, db / 20.0)
				var d: PackedByteArray = st.data
				for i in range(0, d.size() - 1, 2):
					d.encode_s16(i, clampi(int(d.decode_s16(i) * g), -32768, 32767))
				st.data = d
	elif ext == "mp3":
		st = AudioStreamMP3.new()
		st.data = FileAccess.get_file_as_bytes(full)
	elif ext == "ogg" and ClassDB.class_has_method("AudioStreamOggVorbis", "load_from_file"):   # parity: Godot 4.1 has no Ogg loader for a file (4.2 on)
		st = ClassDB.instantiate("AudioStreamOggVorbis").call("load_from_file", full)
	if st == null:
		plog("sounds: cannot play %s on this engine (%s)" % [full.get_file(), Engine.get_version_info().string])
	snd_cache[ck] = st
	return st


# the effects' slots for the music mode now (the game's own where the mode has none)
func _snd_apply() -> void:
	for k in snd_sfx0:
		var own = snd_sfx0[k]
		var rule := _snd_rule(own.resource_path)
		if rule.is_empty():
			_Audio.sfx[k] = own
			continue
		var r := AudioStreamRandomizer.new()
		r.random_pitch = 1.0
		r.random_volume_offset_db = 0.0
		var names := []
		if rule[0] == "jukebox song":
			r.playback_mode = AudioStreamRandomizer.PLAYBACK_RANDOM_NO_REPEATS
			for s in rule[1]:
				var st = _snd_stream(s[2], snd_db())
				if st != null:
					r.add_stream(-1, st, float(s[1]))
					names.append(s[2].get_file())
		else:
			r.playback_mode = AudioStreamRandomizer.PLAYBACK_RANDOM_NO_REPEATS if rule[2] else AudioStreamRandomizer.PLAYBACK_SEQUENTIAL
			for f in rule[1]:
				var st = own if f == "" else _snd_stream(f, snd_db())
				if st != null:
					r.add_stream(-1, st)
					names.append("the game's own" if f == "" else f.get_file())
		if names.is_empty():
			_Audio.sfx[k] = own
			continue
		_Audio.sfx[k] = r.get_stream(0) if r.streams_count == 1 else r
		plog("sounds: %s -> %s (music mode %d, %s)" % [k, " / ".join(names), snd_mode, rule[0]])


# voice and music: ours in place of the game's sound as its player starts it
func _snd_watch(p, st: Dictionary, music: bool) -> void:
	if p == null or not p.playing or p.stream == null:
		if st["ours"] != null and p != null:
			p.volume_db = st["db0"]
		st["ours"] = null
		st["seen"] = null
		st["pos"] = 0.0
		return
	var pos: float = p.get_playback_position()
	if p.stream == st["ours"]:
		st["pos"] = pos
		return
	var fresh: bool = p.stream != st["seen"] or pos < st["pos"]
	st["seen"] = p.stream
	st["pos"] = pos
	if not fresh:
		return
	if st["ours"] != null:
		p.volume_db = st["db0"]
		st["ours"] = null
	var own = p.stream
	# PAD-2358: Barrels of Fun's games say a line of their own on a flipper in attract; ours plays there instead
	if p == _Audio.voice_player and snd_flip_t > 0.0 and b_now() - snd_flip_t < 0.3 and _attract():
		snd_flip_t = 0.0
		st["db0"] = p.volume_db
		p.volume_db = -80.0         # silent, not stopped: the game goes on from its end
		st["ours"] = own
		plog("sounds: the game's own flipper line in attract (%s) kept quiet" % own.resource_path.get_file())
		return
	if own.resource_path == "" or not _snd_wanted(own.resource_path):
		return
	var got := snd_pick(own.resource_path)
	if got[0] == "":
		return
	var s = _snd_stream(got[0])
	if s == null:
		return
	if music:
		var loops: bool = ("loop" in own and own.loop) or (own is AudioStreamWAV and own.loop_mode != AudioStreamWAV.LOOP_DISABLED)
		if loops and s is AudioStreamWAV:
			s.loop_mode = AudioStreamWAV.LOOP_FORWARD
			s.loop_end = s.data.size() / (2 if s.format == AudioStreamWAV.FORMAT_16_BITS else 1) / (2 if s.stereo else 1)
		elif loops and "loop" in s:
			s.loop = true
	st["db0"] = p.volume_db
	p.stream = s
	p.volume_db = st["db0"] + snd_db()
	p.play()
	st["ours"] = s
	st["seen"] = s
	st["file"] = got[0].get_file()
	st["mode"] = snd_mode
	plog("sounds: %s -> %s (music mode %d, %s)" % [own.resource_path.get_file(), got[0].get_file(), snd_mode, got[1]])


func snd_tick() -> void:
	if ls != null:
		ls.hear()           # PAD-2358: the game's song, before ours takes its place
	if not snd.is_empty():
		_snd_watch(_Audio.voice_player, snd_voice, false)
		if host == "cooper":
			_snd_watch(_Audio.topper_player, snd_topper, false)      # PAD-2358: the topper's own voice
		_snd_watch(_Audio.music_player, snd_music, true)
		_cm_watch()
	if ls != null:
		if cm_ours != null:
			ls.play(cm_file.get_file(), cm_mode, cm_ours.get_instance_id())
		elif snd_music["ours"] != null:
			ls.play(snd_music["file"], snd_music["mode"], 0)
		else:
			ls.play("", 1, 0)


# ---- PAD-2358: a game whose songs are clips of one stream (Winchester's Music autoload, an AudioStreamInteractive).
# Its scripts reach into that stream, so it stays where it is: ours plays beside it on the same bus and the game's
# own is turned down.  A clip that moves on by itself (a song's start into its loop) is still the same song.
var cm_down := false      # a mode's own music is playing
var cm_ours = null        # our player
var cm_file := ""         # and what it plays
var cm_mode := 1          # picked in this music mode
var cm_seen := []         # [which play, clip, the game's name for the song]
var cm_db0 = null         # the game's own level while it is turned down
var cm_at := []           # clip_song()'s
var cm_t0 := 0


# {at: [which play, clip, round of its loop], paths: the clip's files, stream: its first file}, or {}: no song on
func clip_song() -> Dictionary:
	if _Music == null or not _Music.playing or _Music.stream == null or _Music.stream.get_class() != "AudioStreamInteractive":
		cm_at = []
		return {}
	var pb = _Music.get_stream_playback()
	var clip := -1
	if pb.has_method("get_current_clip_index"):     # Godot 4.4 on
		clip = pb.get_current_clip_index()
	else:
		for i in _Music.stream.clip_count:
			if str(_Music.stream.get_clip_name(i)) == _Music.now_playing:
				clip = i
	if clip < 0:
		return {}
	var st = _Music.stream.get_clip_stream(clip)
	var parts := [st]
	if st != null and st.get_class() == "AudioStreamSynchronized":      # one song in layers
		parts = range(st.stream_count).map(func(i): return st.get_sync_stream(i))
	parts = parts.filter(func(x): return x != null and x.resource_path != "")
	if parts.is_empty():
		return {}
	var at := [pb.get_instance_id(), clip]
	if at != cm_at:
		cm_at = at
		cm_t0 = Time.get_ticks_msec()
	var ms := int(parts[0].get_length() * 1000.0)
	var n: int = floori(float(Time.get_ticks_msec() - cm_t0) / ms) if ms > 0 and _snd_loops(parts[0]) else 0
	return {"at": at + [n], "paths": parts.map(func(x): return x.resource_path), "stream": parts[0]}


func _snd_loops(st) -> bool:
	return ("loop" in st and st.loop) or (st is AudioStreamWAV and st.loop_mode != AudioStreamWAV.LOOP_DISABLED)


func _snd_set_loop(s, on: bool) -> void:
	if s is AudioStreamWAV:
		s.loop_mode = AudioStreamWAV.LOOP_FORWARD if on else AudioStreamWAV.LOOP_DISABLED
		s.loop_end = s.data.size() / (2 if s.format == AudioStreamWAV.FORMAT_16_BITS else 1) / (2 if s.stereo else 1)
	elif "loop" in s:
		s.loop = on


func _cm_level() -> void:
	if _Music == null:
		return
	if cm_down or cm_ours != null:
		if cm_db0 == null:
			cm_db0 = _Music.volume_db
		_Music.volume_db = -80.0
	elif cm_db0 != null:
		_Music.volume_db = cm_db0
		cm_db0 = null
	if cm_ours != null:
		cm_ours.volume_db = -80.0 if cm_down else cm_db0 + snd_db()


func _cm_stop() -> void:
	if cm_ours != null:
		cm_ours.stop()
		cm_ours.queue_free()
		cm_ours = null
		cm_file = ""
	_cm_level()


func _cm_watch() -> void:
	if _Music == null:
		return
	var now := clip_song()
	if now.is_empty():
		# the game's song ran to its end but was not taken off: ours may be longer, and plays out
		if cm_ours != null and not (cm_ours.playing and not _Music.playing and not _Music.music_requests.is_empty()):
			_cm_stop()
		cm_seen = []
		return
	var seen := [now["at"][0], now["at"][1], _Music.now_playing]
	if seen == cm_seen:
		return
	var moved_on: bool = not cm_seen.is_empty() and cm_seen[0] == seen[0] and cm_seen[2] == seen[2]
	cm_seen = seen
	var path := ""
	for x in now["paths"]:
		if path == "" and _snd_wanted(x):
			path = x
	var rule := _snd_rule(path) if path != "" else []
	if rule.is_empty():
		_cm_stop()
		return
	if moved_on and cm_ours != null:
		var files: Array = rule[1].map(func(x): return x[2]) if rule[0] == "jukebox song" else rule[1]
		if cm_file in files:
			_snd_set_loop(cm_ours.stream, _snd_loops(now["stream"]))
			if not cm_ours.playing:
				cm_ours.play()
			return
	var got := snd_pick(path)
	var s = _snd_stream(got[0]) if got[0] != "" else null
	_cm_stop()
	if s == null:
		return
	_snd_set_loop(s, _snd_loops(now["stream"]))
	cm_ours = AudioStreamPlayer.new()
	cm_ours.stream = s
	cm_ours.bus = _Music.bus
	cm_file = got[0]
	cm_mode = snd_mode
	add_child(cm_ours)
	_cm_level()
	cm_ours.play()
	plog("sounds: %s -> %s (music mode %d, %s)" % [path.get_file(), cm_file.get_file(), snd_mode, got[1]])


func _snd_play(full: String, why: String) -> void:
	var st = _snd_stream(full)
	if st == null:
		return
	var p := AudioStreamPlayer.new()
	p.stream = st
	p.bus = "sfx"
	p.volume_db = snd_db()
	add_child(p)
	p.finished.connect(p.queue_free)
	p.play()
	plog("sounds: %s -> %s (music mode %d)" % [why, full.get_file(), snd_mode])


func _snd_switch(sw) -> void:
	var n := int(sw)
	if snd_shots.has(n):
		var running := _running_modes()
		for s in snd_shots[n]:
			if s[1] == "" or s[1] in running:
				_snd_play(s[0], "%s hit%s" % [_Switches.items[n].name, (" in " + s[1]) if s[1] != "" else ""])
				break
	if n in snd_flips and _attract() and not page_open:
		var now := b_now()
		if host == "cooper":
			snd_flip_t = now
		if now - snd_att_t >= float(snd["agap"]):
			var at: Array = snd["attract"]
			_snd_play(at[snd_att_k % at.size()], "%s in attract" % _Switches.items[n].name)
			snd_att_k += 1
			snd_att_t = now


func snd_rows() -> Array:
	if not snd_rows_on():
		return []
	var rows := [["Music Mode", snd["names"].duplicate(), snd_mode - 1, -4]]
	var vals := []
	for x in range(-SND_DB, SND_DB + 1):
		vals.append("%+d dB" % x if x != 0 else "0 dB")
	for m in range(1, snd["names"].size() + 1):
		rows.append(["Mode %d Loudness" % m, vals, snd_loud[m] + SND_DB, -10 - m])
	return rows


func snd_put(row: Array, i: int) -> void:
	if row[3] == -4:
		snd_mode = i + 1
	else:
		snd_loud[-10 - row[3]] = i - SND_DB
	_snd_apply()


func snd_settings_text() -> String:
	if not snd_rows_on():
		return ""
	var text := _cal_music_text()      # PAD-2577
	for m in range(1, snd["names"].size() + 1):
		text += "mloud%d = %d\n" % [m, snd_loud[m]]
	return text


# ============================================================================ accessibility (PAD-2138)
# title.cfg colour_blind = off|red_green|blue_yellow puts a Color Blind row on the settings page (the title's choice
# by default) and spoken_scores = on a Spoken Scores row (Off by default); both saved in pad_settings.cfg.  On Looney
# Tunes the game's Leds script is swapped for a subclass whose five colour writes (_set_color, _blink, _pulse,
# _set_color_12bit, _set_color_full_color) remap every colour it sends to the board, the game's shows and ours.  On
# Barrels of Fun only our own lamps are remapped.  The remap and the words are core/accessibility.py's; the words are
# the speak_NN_<word>.wav files the build puts in modes/speak.
const AC_CVD_KEYS := ["off", "red_green", "blue_yellow"]
const AC_CVD_NAMES := ["Off", "Red-Green", "Blue-Yellow"]
const AC_CVD_ROW := "Color Blind"
const AC_SP_ROW := "Spoken Scores"
const AC_CVD_ID := -9
const AC_SP_ID := -90
const AC_MAP := [[[0, -50], [250, 1050], [500, 1550], [1200, 1900], [1800, 2100], [2400, 2600], [2750, 3350],
		[3000, 3400], [3600, 3550]],
		[[0, 0], [250, 250], [500, 400], [1200, 1350], [1800, 2000], [2400, 2300], [2750, 2900], [3000, 3050],
		[3600, 3600]]]
const AC_WORDS := ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven",
		"twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen", "twenty", "thirty",
		"forty", "fifty", "sixty", "seventy", "eighty", "ninety", "hundred", "thousand", "million", "billion",
		"player", "points"]
const AC_HOLD := 2.0
const AC_GAP := 0.04
const AC_AGAIN := 30.0
var ac_cvd_on := false
var ac_cvd := 0
var ac_sp_on := false
var ac_sp := 0
var ac_hooked := false
var ac_count := 0
var ac_seen := {}
var ac_said := 0
var ac_said_at := -100.0
var ac_said_n := -1
var ac_said_p := -1
var ac_q := []
var ac_n := 0
var ac_busy_to := 0.0
var ac_end = null
var ac_last = null
var ac_hold_t0 := 0.0
var ac_holding := false
var ac_hold_said := false
var ac_scores := [0, 0, 0, 0]
var ac_player: AudioStreamPlayer = null
var pad_rng := RandomNumberGenerator.new()      # our own draws (a new one starts random); a competition ball seeds it


# Barrels of Fun's Leds: board_dict[board] is the list of [led, Color] its next command sends. The command goes out with
# our colours; the game keeps the colour it asked for as the lamp's (current_color)
const AC_BOF_LEDS := """
func generate_command(_board: String) -> PackedByteArray:
	if _pad_rt == null or (_pad_rt.ac_cvd == 0 and _pad_rt.lc_to.is_empty()):
		return super(_board)
	var theirs = board_dict[_board]
	var ours = theirs.duplicate()
	for i in range(ours.size()):
		var c: Color = theirs[i][1]
		var o = _pad_rt.ac_rgb(theirs[i][0], c.r8, c.g8, c.b8)
		ours[i] = [theirs[i][0], Color8(o[0], o[1], o[2], c.a8)]
	board_dict[_board] = ours
	var out = super(_board)
	for e in theirs:
		items[e[0]].current_color = e[1]
	return out
"""


func ac_any() -> bool:
	return ac_cvd_on or ac_sp_on


# title.cfg `lamp_colours = red ff8800, blue 00ff40` (PAD-2635): the game's nine colours as the project shows them, no
# row.  It waits while a colour-blind preset is on, and an LED one of our modes or shows holds keeps their colour.
const LC_NAMES := ["red", "orange", "yellow", "green", "cyan", "blue", "purple", "magenta", "white"]
const LC_GAME := [0xff0000, 0xff6000, 0xffd000, 0x00ff00, 0x00ffff, 0x0000ff, 0x8000ff, 0xff00ff, 0xffffff]
const LC_HUES := [0, 225, 489, 1200, 1800, 2400, 2701, 3000, 3600]
var lc_to := []             # the nine colours; empty: the game's own
var lc_ours := {}           # the LEDs we hold
var lc_kept := {}          # the LEDs of ours the log has named


# the nine colours title.cfg's lamp_colours asks for, or [] (off, nothing changed, not readable)
static func lc_parse(value: String) -> Array:
	var to := LC_GAME.duplicate()
	for part in value.split(","):
		var w := part.strip_edges().to_lower().split(" ", false)
		if w.size() == 0 or (w.size() == 1 and (w[0] == "on" or w[0] == "yes")):
			continue
		if w.size() != 2 or not w[0] in LC_NAMES or not w[1].trim_prefix("#").is_valid_hex_number():
			return []
		to[LC_NAMES.find(w[0])] = w[1].trim_prefix("#").hex_to_int() & 0xffffff
	return [] if to == LC_GAME else to


# rgb (0xRRGGBB) with the nine colours changed to `to`; core/lamp_colours.py remap_to
static func lc_remap(rgb: int, to: Array) -> int:
	var r := (rgb >> 16) & 255
	var g := (rgb >> 8) & 255
	var b := rgb & 255
	var mx := maxi(r, maxi(g, b))
	var mn := mini(r, mini(g, b))
	var d := mx - mn
	var h := 0
	if d > 0:
		if mx == r:
			h = 600 * (g - b) / d
		elif mx == g:
			h = 600 * (b - r) / d + 1200
		else:
			h = 600 * (r - g) / d + 2400
		h = posmod(h, 3600)
	var i := 0
	while i < 7 and h >= LC_HUES[i + 1]:
		i += 1
	var j := (i + 1) % 8
	var out := 0
	for sh in [16, 8, 0]:
		var di: int = ((int(to[i]) >> sh) & 255) - ((int(LC_GAME[i]) >> sh) & 255)
		var dj: int = ((int(to[j]) >> sh) & 255) - ((int(LC_GAME[j]) >> sh) & 255)
		var dw: int = ((int(to[8]) >> sh) & 255) - ((int(LC_GAME[8]) >> sh) & 255)
		var a: int = di + (dj - di) * (h - int(LC_HUES[i])) / (int(LC_HUES[i + 1]) - int(LC_HUES[i]))
		out |= clampi(((rgb >> sh) & 255) + (d * a + mn * dw) / 255, 0, 255) << sh
	return out


# rgb (0xRRGGBB) as colour-blind preset 1 (red-green) or 2 (blue-yellow) shows it
static func ac_remap(rgb: int, preset: int) -> int:
	if preset != 1 and preset != 2:
		return rgb & 0xffffff
	var r := (rgb >> 16) & 255
	var g := (rgb >> 8) & 255
	var b := rgb & 255
	var mx := maxi(r, maxi(g, b))
	var mn := mini(r, mini(g, b))
	var d := mx - mn
	if d == 0:
		return rgb & 0xffffff
	var h := 0
	if mx == r:
		h = 600 * (g - b) / d
	elif mx == g:
		h = 600 * (b - r) / d + 1200
	else:
		h = 600 * (r - g) / d + 2400
	h = posmod(h, 3600)
	var pts: Array = AC_MAP[preset - 1]
	var o := h
	for k in range(pts.size() - 1):
		var a: int = pts[k][0]
		var oa: int = pts[k][1]
		var bb: int = pts[k + 1][0]
		var ob: int = pts[k + 1][1]
		if a <= h and h < bb:
			var dd := posmod(ob - oa, 3600)
			if dd > 1800:
				dd -= 3600
			o = oa + dd * (h - a) / (bb - a)
			break
	o = posmod(o, 3600)
	var sector := o / 600
	var f := o % 600
	var rise := mn + d * f / 600
	var fall := mx - d * f / 600
	var out: Array = [[mx, rise, mn], [fall, mx, mn], [mn, mx, rise], [mn, fall, mx], [rise, mn, mx], [mx, mn, fall]][sector]
	return (out[0] << 16) | (out[1] << 8) | out[2]


static func _ac_below_thousand(n: int) -> Array:
	var out := []
	if n >= 100:
		out += [n / 100, 28]
		n %= 100
	if n >= 20:
		out.append(20 + n / 10 - 2)
		n %= 10
	if n > 0:
		out.append(n)
	return out


# the word numbers (into AC_WORDS) that say n
static func ac_number(n: int) -> Array:
	if n <= 0:
		return [0]
	var out := []
	for sw in [[1000000000, 31], [1000000, 30], [1000, 29]]:
		if n >= sw[0]:
			var hi: int = n / sw[0]
			out += _ac_below_thousand(hi % 1000) if hi < 1000 else ac_number(hi)
			out.append(sw[1])
			n %= sw[0]
	return out + _ac_below_thousand(n)


func ac_word_path(i: int) -> String:
	return dir.path_join("speak").path_join("speak_%02d_%s.wav" % [i, AC_WORDS[i]])


# title.cfg's two keys, then the operator's saved rows
func ac_load(title: Dictionary) -> void:
	var k := str(title.get("colour_blind", "off")).strip_edges().to_lower()
	ac_cvd = AC_CVD_KEYS.find(k) if k in AC_CVD_KEYS else 0
	ac_cvd_on = ac_cvd != 0
	ac_sp_on = str(title.get("spoken_scores", "off")).strip_edges().to_lower() in ["on", "yes", "1"]
	ac_sp = 0
	lc_to = lc_parse(str(title.get("lamp_colours", "")))
	if not lc_to.is_empty():
		var changed := []
		for i in range(9):
			if lc_to[i] != LC_GAME[i]:
				changed.append("%s %06x" % [LC_NAMES[i], lc_to[i]])
		plog("lamp colours: " + ", ".join(changed))
	if not ac_any():
		return
	var got := {}
	if FileAccess.file_exists(settings_path):
		got = parse(FileAccess.get_file_as_string(settings_path))
	var s := str(got.get("colour_blind", "")).strip_edges().to_lower()
	if ac_cvd_on and s in AC_CVD_KEYS:
		ac_cvd = AC_CVD_KEYS.find(s)
	if ac_sp_on and str(got.get("spoken_scores", "")).strip_edges() != "":
		ac_sp = 1 if str(got["spoken_scores"]).strip_edges().to_lower() == "on" else 0
	if ac_cvd_on:
		plog("colour-blind inserts: %s on the settings page" % AC_CVD_NAMES[ac_cvd])
	if ac_sp_on:
		var n := 0
		for i in range(AC_WORDS.size()):
			if FileAccess.file_exists(ac_word_path(i)):
				n += 1
		plog("spoken scores: %s on the settings page; %d of %d words in %s" % ["On" if ac_sp == 1 else "Off", n,
			AC_WORDS.size(), dir.path_join("speak")])
		if n < AC_WORDS.size():      # PAD-2357: a row that could say only some numbers is no use
			ac_sp_on = false
			plog("spoken scores: off, no row - it needs every word")


func ac_settings_text() -> String:
	var text := ""
	if ac_cvd_on:
		text += "colour_blind = %s\n" % AC_CVD_KEYS[ac_cvd]
	if ac_sp_on:
		text += "spoken_scores = %s\n" % ("on" if ac_sp == 1 else "off")
	return text


func ac_rows() -> Array:
	var rows := []
	if ac_cvd_on:
		rows.append([AC_CVD_ROW, AC_CVD_NAMES.duplicate(), ac_cvd, AC_CVD_ID])
	if ac_sp_on:
		rows.append([AC_SP_ROW, ["Off", "On"], ac_sp, AC_SP_ID])
	return rows


func ac_put(row: Array, i: int) -> void:
	if row[3] == AC_CVD_ID:
		ac_cvd = i
		plog("colour-blind inserts: %s" % AC_CVD_NAMES[i])
	else:
		ac_sp = i


# one colour on its way to the board, remapped: [r, g, b] back; top = 255 (bytes) or 15 (the 12-bit write)
func ac_rgb(num, r, g, b, top: int = 255) -> Array:
	var p := ac_cvd
	if p == 0 and (lc_to.is_empty() or lc_ours.has(int(num))):
		if not lc_to.is_empty() and lc_kept.size() < 8 and not lc_kept.has(int(num)):
			lc_kept[int(num)] = true
			plog("lamp colours: led %s keeps our own %s" % [str(num), str([r, g, b])])
		return [r, g, b]
	var k := 1 if top == 255 else 17
	if top != 255 and (int(r) > 15 or int(g) > 15 or int(b) > 15):
		k = 1
	var v := ((int(r) * k) & 255) << 16 | ((int(g) * k) & 255) << 8 | ((int(b) * k) & 255)
	var o := ac_remap(v, p) if p != 0 else lc_remap(v, lc_to)
	if o == v:
		return [r, g, b]
	if not ac_seen.has(v):
		ac_seen[v] = true
		ac_count += 1
	if ac_said < 8:
		ac_said += 1
		plog("%s: led %s shown %06x for the game's %06x" % ["colour-blind inserts" if p != 0 else "lamp colours", str(num), o, v])
	if k == 17:
		return [roundi((o >> 16 & 255) / 17.0), roundi((o >> 8 & 255) / 17.0), roundi((o & 255) / 17.0)]
	return [o >> 16 & 255, o >> 8 & 255, o & 255]


# The game's Leds script swapped for a subclass that remaps its colour writes; its state kept. Looney Tunes writes each
# colour with a call of its own; Barrels of Fun's Leds gathers them and builds one command a board (PAD-2357)
func ac_hook_leds() -> void:
	if ac_hooked or not (ac_cvd_on or not lc_to.is_empty()):
		return
	var what := "colour-blind inserts" if ac_cvd_on else "lamp colours"
	var base = _Leds.get_script()
	if base == null or str(base.resource_path) == "":
		plog("%s: the game's Leds has no script file; only ours are remapped" % what)
		return
	var have := {}
	for m in base.get_script_method_list():
		have[m["name"]] = true
	var src: String = "extends \"%s\"\n\nvar _pad_rt = null\n" % str(base.resource_path)
	var done := []
	if host == "gdtoons":
		for f in [["_set_color", "", 255], ["_blink", ", _speed", 255], ["_pulse", "", 255], ["_set_color_12bit", "", 15],
				["_set_color_full_color", "", 255]]:
			if not have.has(f[0]):
				continue
			src += "\nfunc %s(_num, _r, _g, _b%s):\n\tvar c = _pad_rt.ac_rgb(_num, _r, _g, _b, %d) if _pad_rt != null else [_r, _g, _b]\n\treturn super(_num, c[0], c[1], c[2]%s)\n" % [
				f[0], f[1], f[2], f[1]]
			done.append(f[0])
	elif have.has("generate_command") and "board_dict" in _Leds and "items" in _Leds:
		src += AC_BOF_LEDS
		done.append("generate_command")
	if done.is_empty():
		plog("%s: the game's Leds has none of its colour writes; only ours are remapped" % what)
		return
	var s := GDScript.new()
	s.source_code = src
	var err := s.reload()
	if err != OK:
		plog("%s: the Leds subclass did not compile (%s); only ours are remapped" % [what, error_string(err)])
		return
	var keep := {}
	for p in _Leds.get_property_list():
		if p["usage"] & PROPERTY_USAGE_SCRIPT_VARIABLE:
			keep[p["name"]] = _Leds.get(p["name"])
	_Leds.set_script(s)
	for n in keep:
		_Leds.set(n, keep[n])
	_Leds.set("_pad_rt", self)
	ac_hooked = true
	plog("%s: %s's %s remapped (%d values kept)" % [what, base.resource_path, "/".join(done), keep.size()])


func ac_ball_end() -> void:
	if not ac_sp_on:
		return
	var p: int = _Game.current_player_index
	for n in range(mini(4, _Game.players.size())):
		ac_scores[n] = int(_Game.players[n].data.score)
	ac_end = [p + 1, int(ac_scores[p]) if p < 4 else int(_score())]


func ac_game_start() -> void:
	ac_scores = [0, 0, 0, 0]


func ac_say(p0: int, p1: int, scores: Array, why: String) -> void:
	if not ac_q.is_empty():
		return
	var q := []
	for p in range(p0, p1 + 1):
		var s: int = int(scores[p - 1]) if p - 1 < scores.size() else 0
		if p0 != p1 and s == 0:
			continue
		q += [32, p] + ac_number(s)
	if q.is_empty() and p0 != p1:
		q = [32, 1, 0]
	var said := []
	for i in q:
		said.append(AC_WORDS[i])
	plog("spoken scores: %s - says \"%s\"" % [why, " ".join(said)])
	ac_q = q
	ac_n = q.size()
	ac_busy_to = 0.0


func ac_tick() -> void:
	var now := Time.get_ticks_msec() / 1000.0
	if ac_cvd_on and ac_count != ac_said_n and (ac_cvd != ac_said_p or now - ac_said_at >= 10.0):
		ac_said_n = ac_count
		ac_said_p = ac_cvd
		ac_said_at = now
		plog("colour-blind inserts: %s, %d colours shown remapped" % [AC_CVD_NAMES[ac_cvd], ac_count])
	if not ac_sp_on:
		return
	var on := ac_sp == 1
	var end = ac_end
	ac_end = null
	if end != null and on:
		if ac_last != null and ac_last[0] == end[0] and ac_last[1] == end[1] and now - ac_last[2] < AC_AGAIN:
			plog("spoken scores: player %d's ball ended again at the same score - said once" % end[0])
		else:
			ac_last = [end[0], end[1], now]
			var scores := [0, 0, 0, 0]
			while scores.size() < end[0]:
				scores.append(0)
			scores[end[0] - 1] = end[1]
			ac_say(end[0], end[0], scores, "the ball ended")
	var held := on and page_ready and _page_held(page_left) and not _page_held(page_right) and not page_open \
			and not pr_open and st_new == [] and _attract()
	if not held:
		ac_holding = false
		ac_hold_said = false
	elif not ac_holding:
		ac_holding = true
		ac_hold_t0 = now
	elif not ac_hold_said and now - ac_hold_t0 >= AC_HOLD:
		ac_hold_said = true
		ac_say(1, 4, ac_scores, "the left flipper button held in attract")
	if not ac_q.is_empty() and now >= ac_busy_to:
		var i: int = ac_q.pop_front()
		var st = _wav(ac_word_path(i))
		if st == null:
			plog("spoken scores: %s did not load" % ac_word_path(i).get_file())
			ac_q = []
		else:
			if ac_player == null:
				ac_player = AudioStreamPlayer.new()
				ac_player.bus = "voice"
				add_child(ac_player)
			ac_player.stream = st
			ac_player.play()
			ac_busy_to = now + st.get_length() + AC_GAP
		if ac_q.is_empty():
			plog("spoken scores: %d words played" % ac_n)


# ================================================================================== PAD-2373: remote buttons
# The app, over the machine's own remote access, writes "<deadline> [sure] <button> ..." into BT_CTL and the game hears
# those buttons as pressed until the deadline (uptime in 1/100 s); what it is and why it is safe is told in
# tools/jjp_emu/pad_buttons.h, whose words this reads.  Off unless modes/buttons.cfg says "remote_buttons = on"; the same
# file names the game's own switches ("enter = enter", and "door = interlock 0": the door switch, and whether it is
# active with the door open).
const BT_CTL := "/dev/shm/pad-buttons"
const BT_STATE := "/dev/shm/pad-buttons.state"
const BT_MAX_CS := 300
const BT_NAMES := ["back", "minus", "plus", "enter", "start", "left", "right"]
var bt_on := false
var bt_sw := {}             # the button -> its switch
var bt_down := {}
var bt_door := -1           # the door switch, and what it reads with the door open
var bt_door_open := false
var bt_no_door := true
var bt_said := 0
var bt_known := 0            # when the board had told the game its switches: until then every switch reads 0
var bt_was := ""


func bt_setup() -> void:
	var cfg := {}
	var f := FileAccess.open(dir.path_join("buttons.cfg"), FileAccess.READ)
	if f == null:
		return
	while not f.eof_reached():
		var kv := f.get_line().get_slice("#", 0).split("=")
		if kv.size() == 2:
			cfg[kv[0].strip_edges()] = kv[1].strip_edges().split(" ", false)
	f.close()
	if " ".join(cfg.get("remote_buttons", PackedStringArray())) != "on":
		return
	if not _Hw.has_method("_process_data_received") or not (("working_inbound" if host == "gdtoons" else "incoming_data") in _Hw):
		plog("remote buttons: off, this game reads its board another way")
		return
	var by := {}
	for n in _Switches.items:
		by[str(_Switches.items[n].name)] = int(n)
	for n in BT_NAMES:
		if cfg.has(n) and cfg[n].size() > 0 and by.has(cfg[n][0]):
			bt_sw[n] = by[cfg[n][0]]
	if cfg.has("door") and cfg["door"].size() > 1:
		bt_no_door = false          # a door the game does not have stays shut
		bt_door = by.get(cfg["door"][0], -1)
		bt_door_open = cfg["door"][1] == "1"
	bt_on = true
	plog("remote buttons: on, %s, %s" % [" ".join(bt_sw.keys()) if not bt_sw.is_empty() else "no button found",
		"no door switch" if bt_no_door else "only while the coin door is open"])


func bt_door_word(now: int) -> String:
	if bt_no_door:
		return "none"
	if bt_known == 0 and _Hw.switch_states.any(func(v): return bool(v)):
		bt_known = now
	if bt_known == 0 or now - bt_known < 100 or bt_door < 0 or bt_door >= _Hw.switch_states.size():
		return "shut"
	return "open" if bool(_Hw.switch_states[bt_door]) == bt_door_open else "shut"


func bt_wanted(door: String, now: int) -> Array:
	var f := FileAccess.open(BT_CTL, FileAccess.READ) if FileAccess.file_exists(BT_CTL) else null
	if f == null:
		return []
	var words := f.get_line().left(160).split(" ", false)
	f.close()
	if door == "shut" or words.size() < 2 or not words[0].is_valid_int():
		return []
	var left := words[0].to_int() - now
	if left <= 0 or left > BT_MAX_CS or (door == "none" and not words.has("sure")):
		return []
	return Array(words.slice(1)).filter(func(w): return bt_sw.has(w))


func bt_tick() -> void:
	var f := FileAccess.open("/proc/uptime", FileAccess.READ)
	if f == null:
		return
	var now := int(f.get_line().get_slice(" ", 0).to_float() * 100.0)
	f.close()
	var door := bt_door_word(now)
	if door != bt_was or now - bt_said >= 100:
		bt_was = door
		bt_said = now
		f = FileAccess.open(BT_STATE + ".new", FileAccess.WRITE)
		if f != null:           # whole or not at all: a reader never finds half a line
			f.store_string("pad1 %d %s %s\n" % [now, door, " ".join(bt_sw.keys())])
			f.close()
			DirAccess.rename_absolute(BT_STATE + ".new", BT_STATE)
	var want := bt_wanted(door, now)
	for n in bt_sw:
		if want.has(n) != bt_down.has(n):
			if want.has(n):
				bt_down[n] = true
				plog("remote buttons: %s pressed" % n)
			else:
				bt_down.erase(n)
			bt_board(bt_sw[n], want.has(n))


# One message from the board, through the game's own reader; what the reader still holds of the real board waits
func bt_board(sw: int, on: bool) -> void:
	var held
	if host == "gdtoons":       # Spooky's Warden: '<', 1 or 0, the switch
		held = _Hw.working_inbound
		_Hw.working_inbound = PackedByteArray([60, 1 if on else 0, sw])
		_Hw._process_data_received()
		_Hw.working_inbound = held
	else:                       # Barrels of Fun's FAST board: "-L:05" or "/L:05"; its reader leaves the last line
		held = _Hw.incoming_data
		_Hw.incoming_data = ["%s:%02X" % ["-L" if on else "/L", sw], ""]
		_Hw._process_data_received()
		_Hw.incoming_data = held
