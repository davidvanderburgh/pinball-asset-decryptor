extends RefCounted
# pad_lights.gd - PAD-2529: room lights on the Godot games (Looney Tunes, Dune, Winchester Mystery House, Labyrinth).
# The machine itself tells up to four WLED lights or Home Assistant webhooks what to show: a game starts, a multiball
# runs, a jackpot is scored, a tilt, the game is over.  pad_modes.gd loads it when it is staged and ticks it each frame;
# scorefeed.cfg has its lines (core/room_lights.py writes them), with a score feed or without.
#
# The rules and the numbers are tools/spike2_emu/modes/sdk/room_lights.h's, as in proc/padlights_proc.py: what is WANTED
# is worked out each time, never a queue of what happened, so a light that was away shows what is right now.  What a WLED
# light showed before the game is read first and put back after it.  Each light has an HTTPRequest with a thread of its
# own: a light that is off costs the game nothing.

const MOMENTS := ["playing", "multiball", "jackpot", "tilt", "over", "normal", "save"]
const FLASH := ["jackpot", "tilt"]
const KEEP := ["id", "on", "frz", "bri", "col", "fx", "sx", "ix", "pal"]
const WAIT := 1.5             # s for an answer
const LATE := 1500            # ms: a flash later than this is not shown
const FLASH_MIN := 500        # ms
const GIVE_UP := 600000       # ms after the game
const JACKPOT_GAP := 400      # ms: one jackpot's sounds
const MB_ON := 500            # ms of two balls or more
const MB_OFF := 300
const SOUNDS := 256


class Light:
	var no := 0
	var wled := false
	var url := ""
	var looks := {}               # moment -> [ms, [body, the other half of a pulse]]
	var need_save := false
	var saved := false
	var touched := false
	var preset_due := false
	var save_bad := 0
	var on := true
	var bri := 128
	var preset := 0
	var segs := [{"id": 0}]
	var shows := "over"           # "": not known, a look is on its way
	var was := "over"
	var phase := 0
	var phase_at := 0
	var shot_seq := 0
	var shot_until := 0
	var taken := 0
	var lost := 0
	var fails := 0
	var down := false
	var slowest := 0
	var over_at := 0
	var http: HTTPRequest = null
	var doing := ""               # what is on its way to it
	var doing_phase := 0
	var doing_seq := 0
	var began := 0
	var rest := 0                 # not asked again before then

	# *text* with @on, @bri, @seg and @each(...) as the light showed them before the game; "": not usable
	func body(text: String) -> String:
		var out := ""
		var i := 0
		while i < text.length():
			var at := text.find("@", i)
			if at < 0:
				return out + text.substr(i)
			out += text.substr(i, at - i)
			i = at
			if text.substr(i, 3) == "@on":
				out += "true" if on else "false"
				i += 3
			elif text.substr(i, 4) == "@bri":
				out += str(bri)
				i += 4
			elif text.substr(i, 4) == "@seg":
				out += JSON.stringify(segs, "", false)
				i += 4
			elif text.substr(i, 6) == "@each(":
				var depth := 1
				var e := i + 6
				while e < text.length():
					if text[e] == "(":
						depth += 1
					elif text[e] == ")":
						depth -= 1
						if depth == 0:
							break
					e += 1
				if depth != 0:
					return ""
				var parts := []
				for s in segs:
					if s.has("id"):
						parts.append('{"id":%d,%s}' % [s["id"], text.substr(i + 6, e - i - 6)])
				out += "[" + ",".join(parts) + "]"
				i = e + 1
			else:
				return ""
		return out

	# JSON's numbers are floats here; WLED's are whole
	static func whole(v):
		match typeof(v):
			TYPE_FLOAT:
				return int(v) if v == floorf(v) else v
			TYPE_ARRAY:
				return v.map(func(x): return whole(x))
			TYPE_DICTIONARY:
				var d := {}
				for k in v:
					d[k] = whole(v[k])
				return d
		return v

	# What of a WLED light's own state puts it back; false when this is not one
	func keep(raw: PackedByteArray) -> bool:
		var js := JSON.new()
		if js.parse(raw.get_string_from_utf8()) != OK or not js.data is Dictionary:
			return false
		var st: Dictionary = whole(js.data)
		if st.get("state") is Dictionary:
			st = st["state"]
		if not st.get("on") is bool or not st.get("bri") is int or not st.get("seg") is Array:
			return false
		if st["bri"] < 0 or st["bri"] > 255:
			return false
		var got := []
		for s in st["seg"]:
			if s is Dictionary and s.get("id") is int:
				var d := {}
				for k in KEEP:
					if s.has(k):
						d[k] = s[k]
				got.append(d)
		if got.is_empty():
			return false
		on = st["on"]
		bri = st["bri"]
		segs = got
		var pl = st.get("pl", -1)          # one that was running: its preset starts it again
		preset = pl if pl is int and pl > 0 else 0
		saved = true
		return true


var main = null                   # pad_modes.gd
var audio = null
var lights := []
var room := false                 # PAD-2616: each moment is said in the log as "room: <moment>", with lights or none
var sounds := []                  # the jackpot sounds, by the game's names
var players := []                 # [player, the stream it had, where it was]
var playing := false
var mb := false
var mb_since := -1
var shot := ""
var shot_seq := 0
var shot_at := 0
var base_at := 0
var jp_at := -100000


func _say(text: String) -> void:
	main.plog("room lights: " + text)


func _room(what: String) -> void:
	if room:
		main.plog("room: " + what)


# true when the file has a light, or asks for the moments
func setup(m, path: String, game_audio) -> bool:
	main = m
	audio = game_audio
	_read(FileAccess.get_file_as_string(path))
	if lights.is_empty() and not room:
		return false
	for l in lights:
		l.http = HTTPRequest.new()
		l.http.use_threads = true
		l.http.timeout = WAIT
		l.http.accept_gzip = false
		l.http.max_redirects = 0
		l.http.body_size_limit = 65536
		main.add_child(l.http)
		l.http.request_completed.connect(_done.bind(l))
	_say("armed - %d light(s), %d jackpot sound(s)" % [lights.size(), sounds.size()])
	if room:
		_room("ready")
	return true


func _read(text: String) -> void:
	var re := RegEx.new()
	re.compile("^http://(\\d{1,3})\\.(\\d{1,3})\\.(\\d{1,3})\\.(\\d{1,3})(:(\\d{1,5}))?(/\\S*)?$")
	var by := {}
	for raw in text.split("\n"):
		var ln: String = raw.strip_edges()
		if ln == "room":
			room = true
			continue
		if ln.begins_with("jackpot sound "):
			if sounds.size() < SOUNDS:
				sounds.append(ln.substr(14).strip_edges())
			continue
		if not ln.begins_with("light ") and not ln.begins_with("look "):
			continue
		var w := ln.split(" ", false, 4)
		var no := int(w[1]) if w.size() > 1 and w[1].is_valid_int() else 0
		var bad := ""
		if no < 1 or no > 4:
			bad = "its number is not 1 to 4"
		elif w[0] == "light":
			var u := re.search(w[3]) if w.size() > 3 else null
			var good := u != null
			if good:
				for i in range(1, 5):
					good = good and int(u.get_string(i)) <= 255
				var port := u.get_string(6)
				good = good and (port == "" or (int(port) > 0 and int(port) < 65536))
			if w.size() < 3 or not w[2] in ["wled", "post"]:
				bad = "not a kind of light"
			elif not good:
				bad = "its address is not an http:// one with an IPv4 address"
			else:
				var l := Light.new()
				l.no = no
				l.wled = w[2] == "wled"
				l.url = w[3] if u.get_string(7) != "" else w[3] + "/"
				by[no] = l
		elif not by.has(no):
			bad = "a look of a light that is not there"
		elif w.size() < 5 or not w[2] in MOMENTS or not w[3].is_valid_int() or not w[4].begins_with("{"):
			bad = "not a look"
		else:
			var look: Array = by[no].looks.get(w[2], [0, []])
			look[0] = int(w[3])
			if look[1].size() < 2:
				look[1].append(w[4])
			if w[2] in FLASH or (w[2] in ["playing", "multiball"] and look[1].size() == 2):
				look[0] = maxi(look[0], FLASH_MIN)
			by[no].looks[w[2]] = look
		if bad != "":
			_say("%s - %s" % [ln.left(60), bad])
	var nos := by.keys()
	nos.sort()
	for n in nos:
		lights.append(by[n])


# ---- what the game does

# A game starts (or one going on is started over)
func game() -> void:
	playing = true
	mb = false
	mb_since = -1
	shot = ""
	base_at = Time.get_ticks_msec()
	_room("playing")
	for l in lights:
		if l.touched:             # still as the last game left it: what was kept holds
			continue
		l.need_save = true
		l.saved = false
		l.save_bad = 0
		l.preset_due = false
		l.on = true
		l.bri = 128
		l.segs = [{"id": 0}]
	if not sounds.is_empty():
		players.clear()
		_find(audio)


func over() -> void:
	if not playing:
		return
	playing = false
	mb = false
	shot = ""
	base_at = Time.get_ticks_msec()
	_room("over")
	for l in lights:
		l.over_at = base_at
		if not l.touched:
			l.need_save = false
		_say("light %d - game over: %d look(s) taken so far, %d not taken, the slowest answer %d ms" % [l.no, l.taken,
			l.lost, l.slowest])
		l.slowest = 0


func tilt() -> void:
	_shot("tilt")


func _shot(look: String) -> void:
	if playing:
		shot = look
		shot_at = Time.get_ticks_msec()
		shot_seq += 1
		_room(look)


func _balls(n: int, now: int) -> void:
	if n < 0:
		return
	var many := n >= 2
	if many == mb:
		mb_since = -1
	elif mb_since < 0:
		mb_since = now
	elif now - mb_since >= (MB_ON if many else MB_OFF):
		mb = many
		mb_since = -1
		base_at = now
		_room("multiball on" if many else "multiball off")


# ---- the game's sounds: a jackpot's flashes the lights.  Its players are looked at, nothing of the game's is touched.

func _find(n) -> void:
	if n == null:
		return
	if n is AudioStreamPlayer or n is AudioStreamPlayer2D:
		players.append([n, null, 0.0])
	for c in n.get_children(true):
		_find(c)


func _hear(now: int) -> void:
	for p in players:
		if not is_instance_valid(p[0]):
			continue
		if not p[0].playing or p[0].stream == null:
			p[1] = null
			p[2] = 0.0
			continue
		var pos: float = p[0].get_playback_position()
		var fresh: bool = p[0].stream != p[1] or pos < p[2]
		p[1] = p[0].stream
		p[2] = pos
		if fresh and _jackpot(p[1]):
			var late := now - jp_at < JACKPOT_GAP
			jp_at = now
			if not late:
				_shot("jackpot")


# the game keeps an effect's stream itself and a voice line's path, each under its name
func _jackpot(stream) -> bool:
	for bank in ["sfx", "voice_lines"]:
		var d = audio.get(bank)
		if not d is Dictionary:
			continue
		for k in sounds:
			var v = d.get(k)
			if v is String:
				if v != "" and v == stream.resource_path:
					return true
			elif v != null and (is_same(v, stream) or (v is Resource and v.resource_path != ""
					and v.resource_path == stream.resource_path)):
				return true
	return false


# ---- each light

func _wanted(l: Light, now: int) -> String:
	if playing and l.looks.has(shot):
		var on: bool = l.shows == shot and l.shot_until > now
		if l.shot_seq != shot_seq:
			if on:
				l.shot_seq = shot_seq          # one flash
			elif l.shows != shot and now - shot_at < LATE:
				return shot
		if l.shot_seq == shot_seq and on:
			return shot
	if playing and mb and l.looks.has("multiball"):
		return "multiball"
	if playing and l.looks.has("playing"):
		return "playing"
	return "over"


# [what to send, which half of a pulse], or []: nothing
func _pick(l: Light, now: int) -> Array:
	var want := _wanted(l, now)
	if not playing and not l.touched and not l.preset_due:
		return []
	if l.need_save and not l.touched:
		if l.wled or l.looks.has("save"):
			return ["save", 0]
		l.need_save = false
	if want == "over" and not l.touched:            # as it was before the game already
		return ["preset", 0] if l.preset_due else []
	if not playing and now - l.over_at > GIVE_UP:
		_say("a light has not answered for ten minutes after the game; it is left as it is")
		l.touched = false
		l.shows = "over"
		return []
	if l.shows == want:
		var look: Array = l.looks.get(want, [0, []])
		if look[1].size() < 2 or not want in ["playing", "multiball"] or now - l.phase_at < look[0]:
			return []
		return [want, 1 - l.phase]
	return [want, 0]


func tick() -> void:
	var now := Time.get_ticks_msec()
	if playing:
		_balls(main._balls_in_play(), now)
		if not sounds.is_empty():
			_hear(now)
	for l in lights:
		if l.doing != "":
			if l.http.get_http_client_status() >= HTTPClient.STATUS_REQUESTING:
				_reached(l)
		elif now >= l.rest:               # a game's start or end does not hurry one that failed
			var got := _pick(l, now)
			if not got.is_empty():
				_send(l, got[0], got[1], now)


# from here on it may have changed, answer or not
func _reached(l: Light) -> void:
	if l.doing in ["save", "preset", ""] or (l.touched and l.shows == ""):
		return
	l.touched = true
	if l.shows != "":
		l.was = l.shows
	l.shows = ""


func _send(l: Light, doing: String, phase: int, now: int) -> void:
	l.doing = doing
	l.doing_phase = phase
	l.doing_seq = shot_seq
	l.began = now
	var text := ""
	if doing == "preset":
		text = '{"ps":%d}' % l.preset
	elif not (doing == "save" and l.wled):
		var look: Array = l.looks.get(doing, [0, [""]])
		if doing == "over" and l.wled and not l.saved and l.looks.has("normal"):
			look = l.looks["normal"]
		text = l.body(look[1][phase])
		if text == "":
			_failed(l, "a look did not fit", 0)
			return
	var heads := PackedStringArray(["User-Agent: PAD-room-lights", "Content-Type: application/json"])
	var err: int = l.http.request(l.url, heads, HTTPClient.METHOD_GET if text == "" else HTTPClient.METHOD_POST, text)
	if err != OK:
		_failed(l, "the request could not be made (error %d)" % err, 0)


func _done(result: int, status: int, _heads, raw: PackedByteArray, l: Light) -> void:
	if l.doing == "":
		return
	var why := ""
	if result == HTTPRequest.RESULT_CANT_CONNECT:
		why = "no connection to it"
	elif result == HTTPRequest.RESULT_TIMEOUT:
		why = "it did not answer"
	elif result != HTTPRequest.RESULT_SUCCESS:
		_reached(l)
		why = "it hung up (result %d)" % result
	else:
		_reached(l)
		if status < 200 or status > 299:
			why = "it refused what was sent"
	if l.doing == "save" and l.wled:
		if why == "" and not l.keep(raw):
			why = "what it shows could not be read"
		if why != "" and status != 0:
			l.save_bad += 1
	if why != "":
		_failed(l, why, status)
	else:
		_took(l)


func _failed(l: Light, why: String, status: int) -> void:
	var now := Time.get_ticks_msec()
	l.lost += 1
	if not l.down:
		_say("light %d - %s%s; it is tried again until it takes one" % [l.no, why,
			" (HTTP %d)" % status if status != 0 else ""])
	l.down = true
	l.fails = mini(1000, l.fails + 1)
	if l.doing == "save" and l.save_bad >= 3 and l.need_save:
		l.need_save = false
		_say("light %d - what it showed could not be read: it gets its normal look at the game's end" % l.no)
	if l.doing == "preset" and l.fails >= 3:
		l.preset_due = false
	l.doing = ""
	l.rest = now + (100 << l.fails if l.fails < 5 else 5000 if playing else 15000)


func _took(l: Light) -> void:
	var now := Time.get_ticks_msec()
	var doing := l.doing
	l.doing = ""
	if l.down:
		_say("light %d - it answers again" % l.no)
	l.down = false
	l.fails = 0
	l.slowest = maxi(l.slowest, now - l.began)
	if doing == "save":
		l.need_save = false
		if l.wled:
			_say("light %d - before the game: %s, brightness %d, %d segment(s)%s" % [l.no, "on" if l.on else "off", l.bri,
				l.segs.size(), ", a playlist running" if l.preset > 0 else ""])
		return
	if doing == "preset":
		l.preset_due = false
		return
	l.taken += 1
	if l.was != doing:
		var since: int = shot_at if doing in FLASH else l.shot_until if l.was in FLASH else base_at
		_say("light %d shows its %s look, %d ms after" % [l.no, doing, now - since])
	l.shows = doing
	l.phase = l.doing_phase
	l.phase_at = now
	if doing in FLASH:
		l.shot_seq = l.doing_seq
		l.shot_until = now + int(l.looks[doing][0])
	if doing == "over":
		l.touched = false
		l.preset_due = l.wled and l.saved and l.preset > 0
