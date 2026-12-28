extends Node
# PAD-2580: chat's vote on the Godot games (Spooky's Looney Tunes, Barrels of Fun), as pad_mode_runtime.c's ct_* does it on
# Stern's (PAD-2555).  A streamer's viewers vote on what happens next; the app counts, this asks it once a second what the
# vote stands at (POST /chat at the score feed's own server), draws it over the game, and does what won.  The app says it
# has votes on in its answer to a live event ("chat":1); without that this never asks.  The request is a node of its own with
# a thread of its own: a slow app delays neither the scores nor the game.  The game is only called from _process.
const POLL := 1000
const WAIT := 30000          # what won is tried this long
const TRY := 500
const LAST := 15000          # the lights and the flippers come back
const FADE := 250.0
const CAN_MAX := 96
const DARK_PRI := 1100       # over our modes' lamps (LED_PRI 1000), under the game's service lamps
const LAYER := 131           # over our own panels, menus and clips

var rt = null                # pad_modes.gd: the game's objects and our modes
var http: HTTPRequest = null
var url := ""
var on := false
var want := false
var over := false
var busy := false
var tries := 0
var next_at := 0
var in_was := false
var game_n := 0              # the feed's game: a new one while the old one's tick was missed
var s_id := 0                # the vote last heard of, and its state
var s_state := ""
var p := {}                  # the vote on the panel: {id, state, left, votes, win, opts [[name, votes]]}
var left_at := 0
var did := 0                 # the vote whose winner was taken on
var act := ""
var trying := false
var try_at := 0
var until := 0
var done := 0                # to be told to the app, until it has heard
var ok := false
var why := ""
var lights_at := 0
var gi_was := false
var dark_at := 0
var cross_at := 0
var up := false
var alpha := 0.0
var bar := [0.0, 0.0, 0.0, 0.0]
var drawn := ""
var layer: CanvasLayer = null
var panel: Control = null


func setup(host_rt) -> void:
	rt = host_rt
	name = "PadChat"
	url = "http://%s/chat" % rt.feed_url.substr(7).split("/")[0]
	http = HTTPRequest.new()
	http.use_threads = true
	http.timeout = 1.5
	http.body_size_limit = 8192
	add_child(http)
	http.request_completed.connect(_answered)
	rt._Ev.ball_ending.connect(func(): _give(true))
	rt._Ev.game_ended.connect(func(): _give(true))
	rt.plog("chat: votes are drawn and carried out when the app has them on")


# The app's answer to a live event: are votes on?  Only turned on here; "off" to /chat turns them off
func live_answer(code: int, body: PackedByteArray) -> void:
	if on or code != 200:
		return
	var d = _json(body)
	if d == null or _int(d.get("chat")) == 0:
		return
	on = true
	want = true
	tries = 0
	next_at = 0
	rt.plog("chat: the app has votes on")


static func _json(body: PackedByteArray):
	var j := JSON.new()
	if j.parse(body.get_string_from_utf8()) != OK or not (j.data is Dictionary):
		return null
	return j.data


static func _int(v) -> int:
	return int(v) if v is float or v is int or v is bool else 0


# ------------------------------------------------------------------ asking
func _process(delta: float) -> void:
	var now := Time.get_ticks_msec()
	var in_game: bool = rt.feed_in_game
	if in_was and (not in_game or rt.feed_games != game_n):      # the game is over: tell it, and give everything back
		over = on and not in_game
		next_at = 0
		trying = false
		done = 0
		up = false
		_give(true)
	in_was = in_game
	game_n = rt.feed_games
	if lights_at != 0:
		_dark(now)
	if (lights_at != 0 and now - lights_at >= LAST) or (cross_at != 0 and now - cross_at >= LAST):
		_give(false)
	if in_game and trying:
		_do_tick(now)
	if on and not busy and now >= next_at and (in_game or over):
		_ask(now, in_game)
	if up or alpha > 0.0:
		_panel_tick(delta, now)


func _ask(now: int, in_game: bool) -> void:
	next_at = now + POLL
	if not in_game:
		over = false
	var err := http.request(url, PackedStringArray(["Content-Type: application/json", "User-Agent: PAD-score-feed",
		"Connection: close"]), HTTPClient.METHOD_POST, body_json(in_game))
	if err == OK:
		busy = true
	else:
		_failed("the connection failed")


func body_json(in_game: bool) -> String:
	var o := {"game": rt.feed_title, "player": rt.feed_player, "ball": rt.feed_ball, "in_play": 1 if in_game else 0,
		"busy": 1 if trying or _running() else 0}
	if not in_game:
		o["over"] = 1
	elif rt._score() < 100:      # 10% of it is nothing
		o["zero"] = 1
	if done != 0:
		o["done"] = {"id": done, "ok": 1 if ok else 0, "why": why}
	if want and in_game:
		o["can"] = can()
	return JSON.stringify(o)


func _answered(result: int, code: int, _headers, body: PackedByteArray) -> void:
	busy = false
	if not on:
		return
	if result != HTTPRequest.RESULT_SUCCESS:
		_failed("it did not answer" if result == HTTPRequest.RESULT_TIMEOUT else "the connection failed")
		return
	var d = _json(body) if code == 200 else null
	if d == null or not (d.get("state") is String):
		_failed("its answer is not a vote")
		return
	take(d)


func _failed(reason: String) -> void:
	tries += 1
	if tries < 5:
		return
	rt.plog("chat: the app is not there (%s) - no votes until it answers a live event again" % reason)
	on = false
	over = false
	up = false
	trying = false


func take(d: Dictionary) -> void:
	tries = 0
	var id := _int(d.get("id"))
	var state: String = d["state"]
	if state == "off":
		rt.plog("chat: votes are off")
		on = false
		up = false
		trying = false
		return
	var opts := []
	for x in (d["opts"] if d.get("opts") is Array else []):
		if x is Array and x.size() >= 2 and opts.size() < 4:
			opts.append([str(x[0]), maxi(0, _int(x[1]))])
	var win := _int(d.get("win"))
	if win < 0 or win > opts.size():
		win = 0
	var votes := _int(d.get("votes"))
	var left := _int(d.get("left"))
	if id != s_id or state != s_state:
		if state == "open":
			rt.plog("chat: vote %d is open, %d choices, %d s" % [id, opts.size(), left])
		elif state == "won" and win > 0:
			rt.plog('chat: vote %d - "%s" won with %d of %d' % [id, opts[win - 1][0], opts[win - 1][1], votes])
		elif state == "none":
			rt.plog("chat: vote %d - nobody voted" % id)
	s_id = id
	s_state = state
	want = _int(d.get("want")) != 0
	left_at = Time.get_ticks_msec()
	var todo: String = d["do"] if d.get("do") is String else ""
	if done != 0 and (todo == "" or id != done):      # heard
		done = 0
	if not rt.feed_in_game:
		up = false
		return
	if todo != "" and id != 0 and id != did:
		did = id
		done = 0
		act = todo
		why = ""
		ok = false
		trying = true
		try_at = left_at
		until = left_at + WAIT
	if not opts.is_empty() and state in ["open", "won", "none"]:
		if id != int(p.get("id", 0)):
			bar = [0.0, 0.0, 0.0, 0.0]
		up = true
		p = {"id": id, "state": state, "left": left, "votes": votes, "win": win, "opts": opts}
	else:
		up = false


# ------------------------------------------------------------------ what can be voted for: only what this game really does
# The game's own modes are left out: neither framework has one call that starts any of them, each keeps its start in its own
# shots (Stern's "stock" choices).
func can() -> Array:
	var out := []
	var t = rt._trough()
	var player = rt._Game.current_player
	if player != null and "score" in player.data:
		out += [["award points", ""], ["handicap points", ""]]
	if t != null and t.has_method("start_ball_save"):
		out.append(["award save", ""])
	if t != null and t.has_method("add_balls"):
		out.append(["award ball", ""])
	if _extra_limit() > 0:
		out.append(["award extra", ""])
	if _can_cross():
		out.append(["handicap flippers", ""])
	if rt._Leds != null and "items" in rt._Leds:
		out.append(["handicap lights", ""])
	for i in range(rt.all.size()):
		var m: Dictionary = rt.all[i]
		if out.size() < CAN_MAX and m["inside"] == "" and str(m["name"]) != "":      # a part of another mode is not one to start
			out.append(["mode %d" % i, str(m["name"]).left(39)])
	return out


# the game's own most extra balls a game; 0: it gives none, or does not say
func _extra_limit() -> int:
	var player = rt._Game.current_player
	if player == null or not ("extra_ball_limit" in rt._Game) or not ("extra_balls_earned" in player.data) \
			or not ("extra_balls_pending" in player.data):
		return 0
	return int(rt._Game.extra_ball_limit)


# Looney Tunes' Flippers.enable(ll, lr, ul, ur, inverted) swaps the buttons itself; Barrels of Fun's enable() takes one
# argument and has no such order: its flippers are rules in the board (told apart by the count, Godot 4.1 gives no names)
func _can_cross() -> bool:
	return rt._Flippers != null and "flippers_enabled" in rt._Flippers and rt._arg_count(rt._Flippers, "enable") == 5


func _running() -> bool:
	return rt.video != null or rt.all.any(func(m): return m["running"])


# ------------------------------------------------------------------ what won
func _do_tick(now: int) -> void:
	if now < try_at:
		return
	try_at = now + TRY
	why = _do()
	if why != "" and now < until:
		return
	trying = false
	ok = why == ""
	done = did
	if act.begins_with("mode "):
		rt.plog("chat: the vote's mode started" if ok else "chat: the vote's mode did not start - %s" % why)
	else:
		rt.plog("chat: %s %s" % [act, "done" if ok else "not done - %s" % why])


# act, now: "" when it is done, else why not (tried again until WAIT is over)
func _do() -> String:
	if rt._Game.tilted:
		return "the ball was tilted"
	if not rt.playing():
		return "the game was between balls"
	if act.begins_with("mode "):
		return _mode(act.substr(5))
	var t = rt._trough()
	match act:
		"award points":
			var pts := maxi(100000, int(rt._score() / 10.0))
			return "" if _points(pts - pts % 10) else "the game did not take the points"
		"handicap points":
			var pts := int(rt._score() / 10.0)
			pts -= pts % 10
			return "" if pts > 0 and _points(-pts) else "there was no score to take from"
		"award save":
			# a save of the game's own that has longer to run is left alone: ours is put on once it has less
			var had: int = int(t.ball_save_timer) if t.ball_save_active else 0
			t.start_ball_save(15, true)
			if not t.ball_save_active or int(t.ball_save_timer) <= had:
				return "the game refused the ball save"
			rt.plog("chat: ball save on, %d s (it was %d)" % [int(t.ball_save_timer), had])
			return ""
		"award extra":
			return "" if _extra() else "the game refused the extra ball"
		"award ball":
			var had: int = rt._balls_in_play()
			if had < 1:
				return "no ball was in play"
			var said: String = rt._add_balls(1)
			if rt._balls_in_play() <= had:
				return "the game refused another ball"
			t.start_ball_save(10, true)
			rt.plog("chat: %s: %d ball(s) in play, %d before" % [said, rt._balls_in_play(), had])
			return ""
		"handicap lights":
			if lights_at != 0:
				return "the lights were not free"
			lights_at = Time.get_ticks_msec()
			dark_at = 0
			gi_was = rt._Leds.get("gi_is_on") == true and rt._Leds.has_method("gi_off")      # Looney's general lighting is no LED
			if gi_was:
				rt._Leds.gi_off()
			_dark(lights_at)
			rt.plog("chat: %d lights are out" % rt._Leds.items.size())
			return ""
		"handicap flippers":
			if not _can_cross() or not rt._Flippers.flippers_enabled or rt.fl_off or rt.pr_flip_off:
				return "the flippers were not free to be crossed"
			rt._Flippers.enable(true, true, true, true, true)
			cross_at = Time.get_ticks_msec()
			rt.plog("chat: the flippers are crossed")
			return ""
	return "the machine did not know it"


# One of our modes, by the gates every other start goes through
func _mode(word: String) -> String:
	if not word.is_valid_int() or int(word) < 0 or int(word) >= rt.all.size():
		return "it is not on this card"
	if _running():
		return "another mode was still running"
	var m: Dictionary = rt.all[int(word)]
	if rt._blocked(m) != "":
		if rt._game_mode(m) != "":
			return "one of the game's own modes was running"
		if m["once"] == "ball" and m["ran_ball"]:
			return "it had already run this ball"
		if m["once"] == "game" and m["ran_game"]:
			return "it had already run this game"
		return "it could not start now"
	rt._earned(m, "chat's vote", true)
	return "" if m["running"] or m["pending"] != "" else "it could not start now"      # pending: it waits for a ball at its start_at


# The points as they are: Game.score() would multiply them.  In the game's co-operative play one score is everybody's
func _points(n: int) -> bool:
	var g = rt._Game
	var player = g.current_player
	if player == null:
		return false
	var was := int(player.data.score)
	var whose: Array = g.players if "play_mode" in g and str(g.play_mode) == "Cooperative" else [player]
	for x in whose:
		x.data.score += n
		var each = x.data.get("ball_scores")
		if each is Dictionary and each.has(g.ball) or each is Array and int(g.ball) < each.size():
			each[g.ball] += n
	for src in [g, rt._Ev]:
		if src.has_signal("update_scores"):
			src.emit_signal("update_scores", g.players)
			break
	if n > 0:
		var replay := get_node_or_null("/root/Replay")
		if replay != null and replay.has_method("check"):
			replay.check()
	else:      # the feed keeps the highest score it saw
		for i in range(mini(4, g.players.size())):
			rt.feed_scores[i] = mini(rt.feed_scores[i], int(g.players[i].data.score))
		rt._feed_live("score")
	rt.plog("chat: the score is %d, it was %d" % [int(player.data.score), was])
	return true


# As the game's own replay award gives one: earned and pending, within the operator's limit
func _extra() -> bool:
	var most := _extra_limit()
	if most <= 0:
		return false
	var d = rt._Game.current_player.data
	if int(d["extra_balls_earned"]) >= most or ("extra_balls_collected" in d and int(d["extra_balls_collected"]) >= most):
		return false
	for k in ["extra_balls_earned", "extra_balls_pending", "extra_balls_collected"]:
		if k in d:
			d[k] += 1
	var t = rt._trough()
	if t != null and t.has_method("update_lamps"):
		t.update_lamps()
	rt.plog("chat: an extra ball, %d waiting" % int(d["extra_balls_pending"]))
	return true


# Every light held off over the game's and our modes'; looked at four times a second, as a ball start or a tilt clears them
func _dark(now: int) -> void:
	if dark_at != 0 and now - dark_at < 250:
		return
	dark_at = now
	var held := {}
	if "manual_commands" in rt._Leds:
		for c in rt._Leds.manual_commands:
			if c["priority"] == DARK_PRI:
				held[c["number"]] = true
	for n in rt._Leds.items:
		var item = rt._Leds.items[n]
		if held.has(n) or (item is Dictionary and item.get("commands") is Dictionary and item["commands"].has(DARK_PRI)):
			continue
		rt._led_on(n, [0, 0, 0], DARK_PRI)


# The lights and the flippers back: after 15 s, or (all) when the ball or the game is over
func _give(all: bool) -> void:
	var now := Time.get_ticks_msec()
	if lights_at != 0 and (all or now - lights_at >= LAST):
		lights_at = 0
		for n in rt._Leds.items:
			rt._Leds.disable(n, DARK_PRI, false)      # ours only: the game's own commands under it stay
		if gi_was and not rt._Leds.gi_is_on:
			rt._Leds.gi_on()
		rt.plog("chat: the lights are the game's again")
	if cross_at != 0 and (all or now - cross_at >= LAST):
		cross_at = 0
		if not all and rt.playing() and rt._Flippers.flippers_enabled:      # a ball's end takes the flippers off itself
			rt._Flippers.enable()
		rt.plog("chat: the flippers are the game's again")


# ------------------------------------------------------------------ the glass: 1360 x 768 as on Stern's, scaled to the screen
const W := 440.0
const ROW := 56.0
const ACCENT := Color("9a5cff")
const SOFT := Color("c9b8f0")
const GOLD := Color("ffd040")


func _left(now: int) -> int:
	return maxi(0, int(p["left"]) - (now - left_at) / 1000)


func _bad() -> bool:
	return did == int(p["id"]) and not trying and not ok


func _panel_tick(delta: float, now: int) -> void:
	if panel == null:
		layer = CanvasLayer.new()
		layer.name = "PadChatVote"
		layer.layer = LAYER
		get_tree().root.add_child(layer)
		panel = Control.new()
		panel.mouse_filter = Control.MOUSE_FILTER_IGNORE
		panel.draw.connect(_draw_panel)
		layer.add_child(panel)
	var step := minf(1.0, delta * 1000.0 / FADE)
	alpha = clampf(alpha + (step if up else -step), 0.0, 1.0)
	for k in range(p["opts"].size()):
		var to: float = float(p["opts"][k][1]) / p["votes"] if p["votes"] > 0 else 0.0
		bar[k] += (to - bar[k]) * step if absf(to - bar[k]) > 0.004 else 0.0
	layer.visible = alpha > 0.0
	var key := "%s %s %s %s" % [alpha, bar, [_left(now), _bad()], p]
	if key != drawn:
		drawn = key
		panel.queue_redraw()


func _box(x: float, y: float, w: float, h: float, c: Color, a: float) -> void:
	c.a = a
	panel.draw_rect(Rect2(x, y, w, h), c)


# words whose line of `size` starts at y, no wider than `most`; align -1 left of x, 0 around it, 1 ending there
func _text(words: String, x: float, y: float, size: float, most: float, align: int, c: Color) -> void:
	var f: Font = ThemeDB.fallback_font
	var mid := y + size * 0.5
	var n := int(size)
	var w := f.get_string_size(words, HORIZONTAL_ALIGNMENT_LEFT, -1, n).x
	if w > most:
		n = maxi(8, int(size * most / w))
		w = f.get_string_size(words, HORIZONTAL_ALIGNMENT_LEFT, -1, n).x
	var at := Vector2(x - (0.0 if align < 0 else w * 0.5 if align == 0 else w), mid + n * 0.36)
	panel.draw_string_outline(f, at, words, HORIZONTAL_ALIGNMENT_LEFT, -1, n, 6, Color(0, 0, 0, alpha))
	c.a = alpha
	panel.draw_string(f, at, words, HORIZONTAL_ALIGNMENT_LEFT, -1, n, c)


func _draw_panel() -> void:
	if p.is_empty() or alpha <= 0.0:
		return
	var view: Vector2 = rt._screen()
	var s := minf(view.x / 1360.0, view.y / 768.0)
	panel.draw_set_transform(Vector2(view.x - 1360.0 * s, 0), 0.0, Vector2(s, s))      # held to the right edge
	var a := alpha
	var x := 884.0 + (1.0 - a) * 60.0
	var y := 36.0
	var opts: Array = p["opts"]
	if p["state"] == "open":
		_box(x, y, W, 54.0 + ROW * opts.size() + 44.0, Color("0b0714"), 0.86 * a)
		_box(x, y, W, 5.0, ACCENT, a)
		_text("CHAT VOTE", x + 16.0, y + 14.0, 34.0, 300.0, -1, Color.WHITE)
		_text(str(_left(Time.get_ticks_msec())), x + W - 16.0, y + 14.0, 34.0, 90.0, 1, GOLD)
		y += 54.0
		for k in range(opts.size()):
			_box(x + 12.0, y, W - 24.0, ROW - 8.0, Color("2a2140"), 0.9 * a)
			if bar[k] > 0.005:
				_box(x + 12.0, y, (W - 24.0) * bar[k], ROW - 8.0, ACCENT, 0.85 * a)
			_text(str(k + 1), x + 26.0, y + 9.0, 30.0, 30.0, -1, GOLD)
			_text(opts[k][0], x + 58.0, y + 10.0, 28.0, 290.0, -1, Color.WHITE)
			_text(str(opts[k][1]), x + W - 26.0, y + 9.0, 30.0, 60.0, 1, Color.WHITE)
			y += ROW
		_text("TYPE THE NUMBER IN CHAT", x + W * 0.5, y + 6.0, 24.0, W - 32.0, 0, SOFT)
		return
	var won: bool = p["state"] == "won" and p["win"] > 0
	var bad := won and _bad()
	_box(x, y, W, 150.0, Color("0b0714"), 0.86 * a)
	_box(x, y, W, 5.0, Color("808080") if bad else GOLD if won else ACCENT, a)
	_text("CHAT CHOSE" if won else "CHAT VOTE", x + W * 0.5, y + 14.0, 30.0, W - 32.0, 0, SOFT)
	if not won:
		_text("NOBODY VOTED", x + W * 0.5, y + 66.0, 40.0, W - 32.0, 0, Color.WHITE)
		return
	var one: Array = opts[p["win"] - 1]
	_text(one[0], x + W * 0.5, y + 52.0, 48.0, W - 32.0, 0, Color.WHITE)
	_text("NOT THIS TIME" if bad else "%d OF %d VOTE%s" % [one[1], p["votes"], "" if p["votes"] == 1 else "S"],
		x + W * 0.5, y + 112.0, 26.0, W - 32.0, 0, Color("ffb000") if bad else SOFT)
