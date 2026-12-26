extends RefCounted
# pad_hold.gd - PAD-2487: the game's own modes and multiballs held off while one of ours runs (Dune, Winchester
# Mystery House, Labyrinth and Looney Tunes).  pad_modes.gd loads it when it is staged; proc/padhold_proc.py is the
# same thing for the P-ROC games, and game_holds.py has the lists (title.cfg: held_game, held_modes, held_multiballs).
#
# Each start is kept shut where the game itself shuts it (a multiball of its own running, say), so a ball is never
# caught for a mode that then does not come and an award is not used up: it is lit again when ours ends.  Dune and
# Winchester have a prevent()/allow() on their modes for exactly this; the other two get their own calls.  The doors
# are looked at ten times a second, because the game opens them again by itself.
# A mode's lines: game_modes = hold | end | ignore, hold_multiballs = yes | no, allow_game_modes = <names>.

const ID := "pad_hold"
const POLICIES := ["hold", "end", "ignore"]
# the game's own prevent key -> what it keeps from starting
const PREVENT := {
	"dune": {
		"battle": ["harvester"],
		"prophecy": ["survive", "ride", "train", "fight", "awaken", "rescue"],
		"dune": ["arrakeen", "sietch", "arrakis", "voice"],
		"desert_power": ["desert_power_multiball"],
		"fedaykin": ["fedaykin_multiball"],
		"hunter": ["hunter"],
		"pain_box_test": ["pain_box_test"],
		"bene_gesserit": ["arena"],      # only while the next award is the arena (_when)
	},
	"winchester": {
		"tour": ["venetian", "twin", "daisy", "eq_daisy", "seance", "basement", "hall", "sarah", "kitchen"],
		"seance_mb": ["seance_multiball"],
		"wheelbarrow_mb": ["wheelbarrow_multiball"],
		"13th_modes": ["13th_webs", "13th_halls", "13th_summons", "13th_virtuoso", "13th_banished"],
		"13th_wiz": ["13th_wizard"],
		"mementos_wiz": ["echoes"],
		"711stairs": ["stair_madness"],
		"reckoning": ["reckoning"],
	},
}
const TOONS := ["toon_hyde", "toon_planetx", "toon_martians", "toon_modulator", "toon_aint", "toon_opera", "toon_hood",
	"toon_transit", "toon_raising", "toon_fire", "toon_figaro", "toon_scared", "toon_bull", "toon_barber",
	"toon_satan", "toon_baseball", "toon_punch", "toon_amuck", "toon_earthquake"]
# the doors of the two games without prevent keys: door -> names; _shut_door and _open_door have a branch for each
const DOORS := {
	"labyrinth": {
		"labyrinth": ["knockers", "bog", "cleaners", "four_guards", "oubliette", "peach", "fireys", "goblin_city",
			"battle_jareth"],
		"brick_keeper": ["tile_goblin_multiball"],
		"friends": ["friend_multiball"],
		"wiseman": ["friendzy", "wiseman_multiball"],
		"tea": ["tea_time"],
	},
	"legends_of_tera": {
		"toons": TOONS,
		"marvin": TOONS,
		"anvils": ["anvil_multiball"],
		"taz": ["tazmania"],
		"mayhem": ["factory_mayhem"],
		"tnt": ["tnt_add"],
		"cliff": ["giant_rocket_mb", "rocket_skates_mb"],
	},
}

# what a door needs of its mode: a build without it has no such door
const NEEDS := {
	"toons": ["toons_controller", "toggle_can_start"], "marvin": ["anvil", "toggle_marvin_can_start"],
	"anvils": ["anvil", "toggle_anvil_mb_can_start"], "taz": ["taz", "can_start"], "mayhem": ["base", "set_mayhem_lit"],
	"tnt": ["tnt", "toggle_tnt_can_start"], "cliff": ["cliff", "update_status"],
	"labyrinth": ["labyrinth_controller", "evt_single_ball_play"], "brick_keeper": ["tile_goblin", "disable_lock"],
	"friends": ["friend_controller", "_add_jackpot_scoop_event"], "wiseman": ["wiseman", "light_collect"],
	"tea": ["ello", "disable_tea_time"],
}

var rt = null
var game := ""
var spelled := {}      # place_key(name) -> the game's own spelling
var mbs := {}
var on := false
var doors := {}        # this build's: door -> names
var shut := {}         # door -> the names it holds
var at := 0


func setup(runtime, title: Dictionary) -> void:
	rt = runtime
	game = str(title.get("held_game", ""))
	for n in _names(title.get("held_modes", "")):
		spelled[rt.place_key(n)] = n
	for n in _names(title.get("held_multiballs", "")):
		spelled[rt.place_key(n)] = n
		mbs[rt.place_key(n)] = true
	var gone := []
	var from: Dictionary = PREVENT.get(game, DOORS.get(game, {}))
	for d in from:
		var c = _mode(NEEDS[d][0]) if NEEDS.has(d) else null
		var names: Array = from[d].filter(func(n): return rt._Modes.all_modes.has(n))
		if names.is_empty() or (NEEDS.has(d) and (c == null or not c.has_method(NEEDS[d][1]))):
			gone.append(d)
		else:
			doors[d] = names
	on = not spelled.is_empty() and not doors.is_empty()
	for m in rt.all:
		var cfg: Dictionary = m["cfg"]
		var pol := str(cfg.get("game_modes", "hold")).strip_edges().to_lower()
		if not (pol in POLICIES):
			rt.plog("%s: game_modes = %s: not hold, end or ignore; hold" % [m["name"], pol])
			pol = "hold"
		m["game_modes"] = pol if on else "ignore"
		m["hold_multiballs"] = not (str(cfg.get("hold_multiballs", "yes")).strip_edges().to_lower() in ["no", "off", "0", "false"])
		m["allow_game_modes"] = _names(cfg.get("allow_game_modes", "")).map(func(x): return rt.place_key(x))
		m["held_told"] = {}
	if on:
		var none := []
		for k in spelled:
			if not rt._Modes.all_modes.has(spelled[k]):
				none.append(spelled[k])
		rt.plog("the game's own modes: %d name(s), %d door(s)%s" % [spelled.size(), doors.size(),
			(", not in this build: " + ", ".join(none + gone)) if not (none + gone).is_empty() else ""])


static func _names(v) -> Array:
	return Array(str(v).replace(",", " ").split(" ", false))


# ------------------------------------------------------------------ what counts
# Whether mode m keeps away from the game's mode k (a place_key)
func minds(m: Dictionary, k: String) -> bool:
	return spelled.has(k) and not (k in m["allow_game_modes"]) and (m["hold_multiballs"] or not mbs.has(k))


# The game's mode m may not run beside now, or ""
func busy(m: Dictionary) -> String:
	if not on or m["game_modes"] == "ignore":
		return ""
	for n in rt._running_modes():
		if minds(m, rt.place_key(n)):
			return n
	return ""


func any_multiball() -> bool:
	return on and rt._running_modes().any(func(n): return mbs.has(rt.place_key(n)))


# A mode of ours starts in the place of the game's k: the game may go on to it
func _taken(k: String) -> bool:
	if rt.blocks != null and rt.blocks.claims(k):
		return true
	return rt.all.any(func(m): return k in m["in_place"] and not m["running"] and rt._blocked(m) == "")


# [mode of ours, names] for a door that is to be shut now, or [].  A door more than one of the game's modes comes
# through is opened for all of them by allow_game_modes naming one.
func _keeper(names: Array) -> Array:
	for m in rt.all:
		if not m["running"] or m["game_modes"] != "hold" or names.any(func(k): return k in m["allow_game_modes"]):
			continue
		var l := names.filter(func(k): return minds(m, k) and not _taken(k))
		if not l.is_empty():
			return [m, l]
	return []


# ------------------------------------------------------------------ the doors
func tick(force := false) -> void:
	if not on:
		return
	var now := Time.get_ticks_msec()
	if not force and now - at < 100:
		return
	at = now
	var told := {}
	for d in doors:
		var names: Array = doors[d]
		var keep := _keeper(names) if _when(d) else []
		if not keep.is_empty():
			_shut_door(d)
			if not shut.has(d):
				shut[d] = keep[1]
			var m: Dictionary = keep[0]
			for k in keep[1]:
				if not m["held_told"].has(k):
					m["held_told"][k] = true
					if not told.has(m["name"]):
						told[m["name"]] = []
					told[m["name"]].append(spelled[k])
		elif shut.has(d) and rt.playing() and _open_door(d):
			shut.erase(d)
			if shut.is_empty():
				rt.plog("the game's own modes may start again")
	for n in told:
		rt.plog("%s: the game's %s held off" % [n, ", ".join(told[n])])


func _when(d: String) -> bool:
	if d != "bene_gesserit":
		return true
	var p = rt._Game.current_player
	return p != null and p.data.bg_order[0] == 2 and not p.data["arena_played"]      # player.gd get_next_bg_award


func _mode(name: String):
	return rt._Modes.all_modes.get(name)


func _shut_door(d: String) -> void:
	if PREVENT.has(game):
		for md in rt._Modes.modes:
			if md != null and d in md.prevent_keys and not (ID in md.preventers.get(d, [])):
				md.prevent(ID, d)
		if d == "reckoning":
			_unready_reckoning()
		return
	var c
	match d:
		"labyrinth":
			c = _mode("labyrinth_controller")
			if c.mode_ready:
				c.evt_multiball_started([ID])
		"brick_keeper":
			c = _mode("tile_goblin")
			if c.lock_active:
				c.evt_multiball_started([ID])
		"friends":
			if _mode("friend_controller").jackpot_lit:
				_mode("scoop_hands").remove_event("friend_jackpot")
		"wiseman":
			c = _mode("wiseman")
			if c.quest_status == c.COMPLETE and not c.complete_pending:      # as its evt_multiball_started has it
				c.complete_pending = true
				c.remove_scoop_event("quest_complete")
				c.remove_target_request("quest_down")
				c.disable_lamps()
		"tea":
			c = _mode("ello")
			if c.tea_time_shot_active:
				c.disable_tea_time()
				_mode("scoop_village").remove_event("tea_time")
		"toons":
			c = _mode("toons_controller")
			if c.can_start:
				c.toggle_can_start(false)
		"marvin":
			c = _mode("anvil")
			if c.marvin_can_start:
				c.toggle_marvin_can_start(false)
		"anvils":
			c = _mode("anvil")
			if c.anvil_mb_can_start:
				c.toggle_anvil_mb_can_start(false)
		"taz":
			c = _mode("taz")
			if c.tazmania_allowed:
				c.can_start(false)
		"mayhem":
			if rt._Game.current_player != null and rt._Game.current_player.data.mayhem_lit:
				c = _mode("base")
				c.set_mayhem_lit(false)
				c.update_mayhem_inserts()
				_mode("crate").remove_event("factory_mayhem")
		"tnt":
			c = _mode("tnt")
			if c.tnt_can_start:
				c.toggle_tnt_can_start(false)
		"cliff":      # the first two locks may go on: the third starts the multiball
			c = _mode("cliff")
			if c.player_balls_locked >= 2 and c.cliff_lock_ready:
				c.cliff_lock_ready = false
				c.update_lamps()


# Opens a door again: true when it is done, false to try again on the next look
func _open_door(d: String) -> bool:
	if PREVENT.has(game):
		for md in rt._Modes.modes:
			if md != null and d in md.prevent_keys and ID in md.preventers.get(d, []):
				md.allow(ID, d)
		return true
	# these look at the game's state only in part, so nothing of its own may be running
	if rt._Game.multiball or rt._balls_in_play() > 1 \
			or rt._running_modes().any(func(n): return spelled.has(rt.place_key(n))):
		return false
	var c
	match d:
		"labyrinth":
			_mode("labyrinth_controller").evt_single_ball_play([])
		"brick_keeper":
			_mode("tile_goblin").evt_single_ball_play([])
		"friends":
			c = _mode("friend_controller")
			if c.jackpot_lit:
				_mode("scoop_hands").remove_event("friend_jackpot")
				c._add_jackpot_scoop_event()
		"wiseman":
			c = _mode("wiseman")
			if c.complete_pending:
				c.evt_single_ball_play([])
		"toons":
			c = _mode("toons_controller")
			c.toggle_can_start(true)
			return c.can_start
		"marvin":
			c = _mode("anvil")
			c.toggle_marvin_can_start(true)
			return c.marvin_can_start
		"anvils":
			_mode("anvil").toggle_anvil_mb_can_start(true)
		"taz":
			_mode("taz").can_start(true)
		"mayhem":
			c = _mode("base")
			c.set_mayhem_lit(true)
			c.update_mayhem_inserts()
		"tnt":
			_mode("tnt").toggle_tnt_can_start(true)
		"cliff":
			_mode("cliff").update_status()
	return true


# Winchester's Spirit Reckoning can be waiting at the hall already: its prevent key only stops it getting ready.
# allow() has it look again (now_allowed).
func _unready_reckoning() -> void:
	var c = _mode("angry_spirits")
	if not c.reckoning_ready:
		return
	c.reckoning_ready = false
	_mode("hall_vuk").remove_event("reckoning")
	c.disable_reckoning_arrow()
	for s in [c.ready_show] + c.hall_shows:
		if is_instance_valid(s):
			s.stop()
	rt.get_node("/root/Events").call_event("remove_hall_request", [c.id])
	rt.get_node("/root/Music").cancel_song("reckoning_ready")


# ------------------------------------------------------------------ past the doors
# The game puts its k in its modes while ours runs: it was already on its way there when ours began, with a ball
# caught for it, so it goes on.  The log says so.
func came(k: String) -> void:
	if not on or not spelled.has(k):
		return
	for m in rt.all:
		if m["running"] and m["game_modes"] == "hold" and minds(m, k):
			rt.plog("%s: the game's %s was already starting: it goes on" % [m["name"], spelled[k]])
			return


func begin(m: Dictionary) -> void:
	m["held_told"] = {}
	tick(true)


func over(_m: Dictionary) -> void:
	tick(true)
