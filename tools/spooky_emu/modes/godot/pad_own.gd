extends RefCounted
# pad_own.gd - PAD-2747: the game's own modes on the practice menu (Barrels of Fun's four games and Looney Tunes).
# pad_modes.gd loads it when it is staged; proc/padown_proc.py is the same thing for the P-ROC games, and
# practice_games.py has the lists (title.cfg: practice_game = <id> | <NAME>).
#
# An id is the name the game's mode controller has for the mode, so whether it runs is Modes.is_running(id).  start()
# does what the game does when a player earns the mode, on the controller that owns it, so the mode's scoring, shows,
# balls and ending are the game's.  It is called when the ball reaches the playfield, but for Bon Jovi's songs: that
# game asks for a song while the ball is in the lane, and lane() puts the one song on its list.

const WAIT := 25.0          # many modes play an intro first: this long until "did not start"
const LANE := 30.0          # a ball that lies in the lane this long: the mode is started there

const STUCK := 10.0         # a toon that finishes with no ball and no clip left to wait for: this long until it is ended

const SONGS := ["song_runaway", "song_give", "song_life", "song_nice", "song_medicine", "song_baby", "song_faith",
	"song_wanted", "song_prayer"]                                      # Bon Jovi, by the game's own number
const LOVE := ["love_ramps", "love_spinner", "love_orbits", "love_targets", "love_frenzy"]
const DUNE := ["arrakeen", "sietch", "arrakis", "voice"]
const PROPHECY := ["train", "survive", "ride", "rescue", "fight", "awaken"]
const ROOMS := {"venetian": 1, "kitchen": 2, "seance": 3, "twin": 4, "basement": 5, "daisy": 6}
const THIRTEENTHS := {"13th_webs": "webs", "13th_halls": "loops", "13th_summons": "summons",
	"13th_virtuoso": "targets", "13th_banished": "combos"}

var rt = null
var game := ""
var all := []
var stuck_at := -1.0


func setup(runtime, title: Dictionary) -> void:
	rt = runtime
	game = str(title.get("game", ""))
	all = []
	for line in str(title.get("practice_game", "")).split("\n", false):
		var id: String = line.get_slice("|", 0).strip_edges()
		var name: String = line.get_slice("|", 1).strip_edges() if line.contains("|") else ""
		if id == "" or name == "":
			continue
		if id != "sand_walk" and not rt._Modes.all_modes.has(id):      # an older build can lack a mode a newer one has
			rt.plog("practice: this build of the game has no %s: left out" % name)
			continue
		all.append({"own": id, "name": name.left(31), "file": id, "cfg": {}, "running": false})


func at(n: String):
	return rt._Modes.access(n)


func running(m: Dictionary) -> bool:
	if m["own"] == "sand_walk":
		var s = at("sand_walk")
		return s != null and s.sandwalk_active == true
	return rt._Modes.is_running(m["own"]) == true


# every frame while the ball is in the lane -> whether the game itself starts the mode from here
func lane(m: Dictionary) -> bool:
	var n := SONGS.find(m["own"])
	if n < 0:
		return false
	var pm = at("pm")
	if pm != null and pm.selecting_song and (pm.menu_options.size() != 1 or pm.menu_options[0] != n):
		rt._Audio.cancel_music(rt.get_node("/root/Values").songs[pm.menu_options[pm.select_index]].menu_loop, true)
		var one: Array[int] = [n]
		pm.menu_options = one
		pm.select_index = 0
		rt._Audio.play_music(rt.get_node("/root/Values").songs[n].menu_loop, pm.priority, true, true, true, false)
		rt.get_node("/root/Events").update_song_select.emit(0, pm.menu_options)
	return true


# Factory Mayhem takes a ball off the count for each part that runs out of power, even the last one while it is still out:
# that ball then drains uncounted, and neither the mode nor the ball ends.  Count it again; the game does the rest.
func _recount(m: Dictionary, now: float) -> void:
	var tr = at("trough")
	if tr.num_balls_in_play > 0:
		stuck_at = -1.0
	elif stuck_at < 0.0:
		stuck_at = now
	elif now - stuck_at >= STUCK:
		stuck_at = -1.0
		rt.plog("practice: %s lost count of its last ball: it is counted again" % m["name"])
		tr.num_balls_in_play = 1
		if tr.num_balls() + tr.num_balls_in_lock() + tr.num_balls_missing >= rt._Game.num_balls_total:
			tr.check_switches()


# every frame of a practice game.  Looney Tunes: a toon the player earns holds the ball for its intro; here the ball is in
# play, and one that drains during the intro makes the toon's ending clip and its start cut each other off.  Nothing then
# calls the toon's wrap_up, which the end of the ball waits for.  Factory Mayhem's and Tazmania's own ending clip can be cut
# off by the end of the ball the same way: their ending_finished.
func unstick(m: Dictionary, now: float) -> void:
	if game != "legends_of_tera":
		return
	var over := "wrap_up" if str(m["own"]).begins_with("toon_") else "ending_finished"
	var t = at(m["own"]) if running(m) else null
	if m["own"] == "factory_mayhem" and t != null and t.get("finishing_up") == false:
		_recount(m, now)
		return
	var waits: bool = t != null and t.get("finishing_up") == true and t.has_method(over)
	if waits and rt.get_node("/root/Values").flags.trough.num_balls_in_play > 0:
		waits = false
	if waits and rt._Game.screen_is_up:
		for c in rt._Game.play_screen_clip.get_connections():
			if c["callable"].get_object().get("is_in_fallback_loop") == false:
				waits = false      # a clip plays: it calls the toon when it is over
	if not waits:
		stuck_at = -1.0
	elif stuck_at < 0.0:
		stuck_at = now
	elif now - stuck_at >= STUCK:
		stuck_at = -1.0
		rt.plog("practice: %s waits for a clip that was cut off: it is ended" % m["name"])
		t.call(over)


func start(m: Dictionary) -> void:
	var id: String = m["own"]
	match game:
		"labyrinth":
			_labyrinth(id)
		"dune":
			_dune(id)
		"winchester":
			_winchester(id)
		"bonjovi":
			_bonjovi(id)
		"legends_of_tera":
			_looney(id)


func _labyrinth(id: String) -> void:
	match id:
		"wiseman_multiball":
			rt._Modes.add(id)
		"friend_multiball":
			rt.get_node("/root/Events").call_event("start_friend_multiball")
		"tile_goblin_multiball":
			rt._Game.start_multiball("TILE_GOBLIN")
			rt._Modes.add(id)
		"tea_time":
			at("ello").tea_time_value = 500000      # its hurry-up starts there, and the jackpots are made from what is left
			at("ello").start_tea_time(null, null)
		"friendzy":
			rt._Modes.add(id)
			rt._Modes.all_modes[id].evt_wiseman_ejected({})
		_:
			var c = at("labyrinth_controller")
			c.selected_mode = id
			c.mode_ready = true
			c.start_mode(at("scoop_village"), "any")      # that scoop does nothing with no ball in it


func _dune(id: String) -> void:
	if id in DUNE:
		at("dune").start_dune_mode(id)
	elif id in PROPHECY:
		var p = rt._Game.current_player
		p.update_mode_arrays()
		var n: int = p.data.available_modes.find(p.prophecy_modes[id].number)
		if n < 0:
			p.data.available_modes.push_front(p.prophecy_modes[id].number)
			n = 0
		p.data.prophecy_mode_index = n
		at("prophecy").start_prophecy(null, null)
	elif id == "harvester":
		at("battle").start_battle(null, null)
	elif id == "desert_power_multiball":
		at("desert_power").start_multiball()
	elif id == "sand_walk":
		at("sand_walk").sandwalk_lit = true
		at("sand_walk").start_sandwalk()
	else:
		rt._Modes.add(id)


func _winchester(id: String) -> void:
	if ROOMS.has(id):
		var t = at("tour")
		t.selected_path = {"room": ROOMS[id]}
		t.start_room(t, "any")
	elif THIRTEENTHS.has(id):
		var f = rt._Game.current_player.features
		for k in f:
			f[k].ready = k == THIRTEENTHS[id]
		at("thirteenths").start_13th()
	elif id == "13th_wizard":
		at("thirteenths").start_13th_wiz(null, null)
	elif id == "wheelbarrow_multiball":
		at("wheelbarrow").start_multiball()
	elif id == "seance_multiball":
		at("seance_control").start_multiball()
	elif id == "echoes":
		var mem = at("mementos")               # lit first: Echoes begins when the ballroom scene that lights it closes
		mem.set_player_data("memento_wizard_ready", true)
		mem.check_wizard_ready()
		if not mem.wizard_lit:
			mem.start_wizard_indication()
		mem.start_memento_wizard()
	elif id == "reckoning":
		at("angry_spirits").start_reckoning(null, null)
	else:
		rt._Modes.add(id)


func _bonjovi(id: String) -> void:
	if id in SONGS:
		if at("pm").selecting_song:
			at("pm").end_selection()
	elif id in LOVE:
		var love = at("love")
		love.love_ready = false
		love.running_list.append(LOVE.find(id))
		love.frenzy_running = id == "love_frenzy"
		rt._Modes.add(love.MODES[LOVE.find(id)])
	else:
		var a = rt._Game.current_player.data.available_moments
		a.erase(id)
		a.push_front(id)
		at("moments").start_moment()


func _looney(id: String) -> void:
	match id:
		"toon_planetx", "toon_martians", "toon_modulator":
			var a = rt._Game.current_player.data.marvin_toons_available
			a.erase(id)
			a.push_front(id)
			at("anvil").start_marvin_mode(null)
		"anvil_multiball":
			at("anvil").start_anvil_multiball()
		"tnt_add":
			at("tnt").start_tnt_mania()
		"giant_rocket_mb", "rocket_skates_mb":
			at("cliff").pending_multiball_name = id
			at("cliff").start_multiball()
		"tazmania":
			rt.get_node("/root/Events").call_event("tazmania_starting")
			rt._Modes.add(id)
		"factory_mayhem":
			at("base").start_factory_mayhem(null)
		_:
			var c = at("toons_controller")
			for n in c.toons.size():
				if c.toons[n].mode == id:
					c.selected_toon = n
			c.actually_start_toon()
