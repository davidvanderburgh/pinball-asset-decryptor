# lightshow.gd - PAD-2358: light shows on a Godot game's cabinet lights (Barrels of Fun's speaker LEDs).
#
# The arithmetic is tools/spooky_emu/modes/proc/lightshow.py's (itself tools/jjp_emu/lightshow.h's), integer for
# integer, and so is the reading of `lights.show`; tests/test_pad2358_bof_ap_dp.py runs both over every pattern.
# pad_modes.gd makes one of these when modes/lights.show is there: hear() before its own music swap (the game's song),
# play() after it (PAD-2639: the file of ours that took the song's place, which may have a show of its own), tick()
# each frame.
extends RefCounted

const CX_NAMES := ["solid", "fade_in", "fade_out", "crossfade", "pulse", "strobe", "sweep_up", "sweep_down", "fill_up",
	"fill_down", "chase_up", "chase_down", "bounce", "center_out", "center_in", "alternate", "rainbow", "sparkle",
	"fire", "meter"]
enum {SOLID, FADE_IN, FADE_OUT, CROSSFADE, PULSE, STROBE, SWEEP_UP, SWEEP_DOWN, FILL_UP, FILL_DOWN, CHASE_UP,
	CHASE_DOWN, BOUNCE, CENTER_OUT, CENTER_IN, ALTERNATE, RAINBOW, SPARKLE, FIRE, METER}
const REC := 21                 # PAD-2688: a light by light pattern (lightshow.h's CX_REC); such a step has it as [6]
const GAME := -1                # show_colour(): the game's own lights here
const M32 := 0xffffffff
const EXTS := ["ogg", "wav", "flac", "opus", "mp3", "m4a", "aif", "aiff"]
const PRI := 990                # over the game's own (its speakers' are 2), under a mode's lamps (pad_modes LED_PRI)


@warning_ignore("integer_division")
static func mix(a: int, b: int, f: int) -> int:
	f = clampi(f, 0, 256)
	var out := 0
	for k in 3:
		var sh := 16 - 8 * k
		var ca := (a >> sh) & 255
		var cb := (b >> sh) & 255
		out |= ((ca + (cb - ca) * f / 256) & 255) << sh
	return out


@warning_ignore("integer_division")
static func hue(h: int) -> int:
	var s := ((h % 1536) + 1536) % 1536
	var f := s % 256
	match s / 256:
		0: return (255 << 16) | (f << 8)
		1: return ((255 - f) << 16) | (255 << 8)
		2: return (255 << 8) | f
		3: return ((255 - f) << 8) | 255
		4: return (f << 16) | 255
	return (255 << 16) | (255 - f)


static func chash(v: int) -> int:
	v &= M32
	v ^= v >> 16
	v = (v * 0x7feb352d) & M32
	v ^= v >> 15
	v = (v * 0x846ca68b) & M32
	v ^= v >> 16
	return v


@warning_ignore("integer_division")
static func band(a: int, b: int, w: int, head: int, trail: int) -> int:
	if w < 0:
		return b
	if w < head:
		return a
	if w < head + trail:
		return mix(a, b, (w - head) * 256 / trail)
	return b


# the colour of a light (side, its place u 0..999, its number k) for step st [fx, ms, a, b, rate, blend], t ms into it
@warning_ignore("integer_division")
static func colour(st: Array, side: int, u: int, k: int, t: int) -> int:
	if int(st[0]) == REC:
		return rec_colour(st[6], k, int(st[4]) + t, int(st[3]) != 0)
	var ms: int = st[1]
	var a: int = st[2]
	var b: int = st[3]
	var rate: int = st[4] if st[4] != 0 else 100
	var f := 256
	if ms != 0 and t < ms:
		f = t * 256 / ms
	var down := 999 - u
	var v := 0
	var d := 0
	match int(st[0]):
		SOLID: return a
		FADE_IN: return mix(0, a, f)
		FADE_OUT: return mix(0, a, 256 - f)
		CROSSFADE: return mix(a, b, f)
		PULSE:
			v = (t % (rate * 2)) * 512 / (rate * 2)
			return mix(b, a, v if v < 256 else 512 - v)
		STROBE: return b if (t / rate) % 2 != 0 else a
		SWEEP_UP: return band(a, b, f * 1500 / 256 - 100 - u, 120, 300)
		SWEEP_DOWN: return band(a, b, f * 1500 / 256 - 100 - down, 120, 300)
		FILL_UP: return a if u < f * 1000 / 256 else b
		FILL_DOWN: return a if down < f * 1000 / 256 else b
		CHASE_UP, CHASE_DOWN:
			v = (((t * 125) & M32) / rate) % 125
			d = (u - v + 125) % 125 if int(st[0]) == CHASE_UP else (u + v) % 125
			return a if d < 40 else b
		BOUNCE:
			d = absi(u - (f * 2 if f < 128 else (256 - f) * 2) * 1000 / 256)
			if d < 100:
				return a
			return mix(a, b, (d - 100) * 256 / 200) if d < 300 else b
		CENTER_OUT: return band(a, b, f * 800 / 256 - 60 - absi(u - 500), 60, 200)
		CENTER_IN: return band(a, b, absi(u - 500) - ((256 - f) * 800 / 256 - 60), 60, 200)
		ALTERNATE:
			d = (1 if side < 0 else 0) if side != 0 else k % 2
			return a if d == (t / rate) % 2 else b
		RAINBOW: return hue((u * 1536) / 1000 + ((t * 1536) & M32) / (rate * 10))
		SPARKLE: return a if chash(k * 7919 + (t / 60) * 104729) % 100 < 18 else b
		FIRE:
			v = chash(k * 7919 + (t / 50) * 104729) % 90
			return mix(0, mix(b, a, down * 256 / 1000 + v - 45), 150 + v)
		METER:
			v = 250 + chash(((t / rate) * 2654435761 + (side + 1)) & M32) % 750
			if u >= v:
				return 0
			return b if u > v - 90 else a
	return 0


@warning_ignore("integer_division")
static func blend(st: Array, prev, side: int, u: int, k: int, t: int) -> int:
	var c := colour(st, side, u, k, t)
	if st[5] != 0 and t < st[5]:
		c = mix(colour(prev, side, u, k, prev[1]) if prev != null else 0, c, t * 256 / int(st[5]))
	return c


# a sound's or file's name -> its song key: the stem, lower case, a JJP sound's `se_` taken off
static func key(name: String) -> String:
	var s := name.replace("\\", "/").get_file().strip_edges()
	if s.get_extension().to_lower() in EXTS:
		s = s.get_basename()
	s = s.to_lower()
	return s.substr(3) if s.begins_with("se_") and s.length() > 3 else s


const LANES := ["blades", "speakers", "blades_r", "speakers_r"]


# PAD-2688: a pattern file's bytes into rec, when they are a whole one: "PADCREC1", period ms, frames, lights, the frames
static func rec_take(rec: Dictionary, raw: PackedByteArray) -> void:
	if raw.size() < 20 or raw.slice(0, 8).get_string_from_ascii() != "PADCREC1":
		return
	var per := raw.decode_u32(8)
	var n := raw.decode_u32(12)
	var li := raw.decode_u32(16)
	if per > 0 and n > 0 and li > 0 and li <= 1024 and raw.size() == 20 + n * li * 3:
		rec["period"] = per
		rec["frames"] = n
		rec["lights"] = li
		rec["px"] = raw


# light k's colour `at` ms in: dark past the end (again: it starts over), for a light it has nothing for, and when its
# file did not load
@warning_ignore("integer_division")
static func rec_colour(rec, k: int, at: int, again: bool) -> int:
	if rec == null or rec["frames"] == 0:
		return 0
	var src: int = k if rec["map"].is_empty() else rec["map"].get(k, -1)
	if src < 0 or src >= rec["lights"]:
		return 0
	var f: int = at / int(rec["period"])
	if again:
		f %= int(rec["frames"])
	if f >= rec["frames"]:
		return 0
	var p: int = 20 + (f * int(rec["lights"]) + src) * 3
	return rec["px"][p] << 16 | rec["px"][p + 1] << 8 | rec["px"][p + 2]


# [lights, shows, patterns] of lights.show's text: lights [lane, side, u, name], shows {loop, name, song, steps: [blades,
# speakers, and PAD-2675 the right sides of the split ones], split: [bool, bool]}, patterns {number: {name, map, ...}}
static func parse(text: String) -> Array:
	var lights := []
	var shows := []
	var recs := {}
	for raw in text.split("\n"):
		var line: String = raw.strip_edges()
		if line == "" or line.begins_with("#"):
			continue
		var w := line.get_slice(" ", 0)
		var rest := line.substr(w.length() + 1)
		if w == "light":
			var p := rest.split(" ", true, 3)
			if p.size() == 4 and p[0].is_valid_int() and p[1].is_valid_int() and p[2].is_valid_int():
				lights.append([1 if int(p[0]) != 0 else 0, clampi(int(p[1]), -1, 1), clampi(int(p[2]), 0, 999), p[3]])
		elif w == "rec":
			var i := rest.get_slice(" ", 0)
			if i.is_valid_int():
				recs[int(i)] = {"name": rest.substr(i.length() + 1).strip_edges(), "map": {}, "period": 1, "frames": 0,
					"lights": 0, "px": PackedByteArray()}
		elif w == "recmap":
			var p := rest.split(" ", false)
			if p.size() > 2 and recs.has(int(p[0])):
				for n in range(2, p.size()):
					recs[int(p[0])]["map"][int(p[1]) + n - 2] = int(p[n])
		elif w == "show":
			var loop := rest.get_slice(" ", 0)
			var nm := rest.substr(loop.length() + 1)
			shows.append({"loop": loop == "1", "name": nm if nm != "" else "Show", "song": "",
				"added": false, "mode": 0, "file": "",
				"steps": [[], [], [], []], "split": [false, false]})
		elif shows.is_empty():
			continue
		elif w == "song":
			shows[-1]["song"] = key(rest)
		elif w == "added":
			shows[-1]["added"] = true
		elif w == "play":
			var m := rest.get_slice(" ", 0)
			if m.is_valid_int():
				shows[-1]["mode"] = int(m)
				shows[-1]["file"] = rest.substr(m.length() + 1).strip_edges()
		elif w == "split":
			if rest == "blades" or rest == "speakers":
				shows[-1]["split"][LANES.find(rest)] = true
		elif w in LANES:
			var p := rest.split(" ", false)
			if p.size() == 6 and (p[0] in CX_NAMES or p[0] == "rec") and p[1].is_valid_int() and p[2].is_valid_hex_number() \
					and p[3].is_valid_hex_number() and p[4].is_valid_int() and p[5].is_valid_int():
				var ms := int(p[1]) if int(p[1]) != 0 else 1
				var st := [CX_NAMES.find(p[0]), ms,
					p[2].hex_to_int() & 0xffffff, p[3].hex_to_int() & 0xffffff, int(p[4]), mini(int(p[5]), ms)]
				if p[0] == "rec":
					st[0] = REC
					st.append(recs.get(st[2]))
				shows[-1]["steps"][LANES.find(w)].append(st)
	return [lights, shows, recs]


# the patterns' files, in cab_rec beside the lights.show at path
static func rec_load(recs: Dictionary, path: String) -> void:
	for i in recs:
		var p := path.get_base_dir().path_join("cab_rec").path_join(str(recs[i]["name"]).get_file())
		if FileAccess.file_exists(p):
			rec_take(recs[i], FileAccess.get_file_as_bytes(p))


# [step (-1: this lane has none), ms into it, over]
static func lane_at(steps: Array, loop: bool, el: int) -> Array:
	if steps.is_empty():
		return [-1, 0, false]
	var total := 0
	for s in steps:
		total += int(s[1])
	if el >= total:
		if not loop:
			return [steps.size(), 0, true]
		el %= total
	var at := 0
	for i in steps.size():
		var ms: int = steps[i][1]
		if el < at + ms:
			return [i, el - at, false]
		at += ms
	return [steps.size(), 0, true]


static func show_colour(p_lights: Array, show: Dictionary, k: int, el: int) -> int:
	var l: Array = p_lights[k]
	var steps: Array = show["steps"][l[0] + (2 if l[1] > 0 and show["split"][l[0]] else 0)]
	var at := lane_at(steps, show["loop"], el)
	if at[0] < 0 or at[2]:
		return GAME
	return blend(steps[at[0]], steps[at[0] - 1] if at[0] > 0 else null, l[1], l[2], k, at[1])


static func done(show: Dictionary, el: int) -> bool:
	for lane in 4:
		if lane > 1 and not show["split"][lane - 2]:
			continue
		var at := lane_at(show["steps"][lane], show["loop"], el)
		if at[0] >= 0 and not at[2]:
			return false
	return true


# ---------------------------------------------------------------------------------------------------- the player
var rt = null                   # pad_modes.gd
var lights := []
var shows := []
var leds := []                  # [k in lights, the game's LED number]
var cur := -1
var t0 := 0                     # when its song started (ms)
var painted := {}               # LED number -> colour
var last := 0
var logged := 0
var heard := 0
var clip_at := []               # rt.clip_song()'s at, the last one heard
var began := []                 # the files of a song that began this tick, for play()
var on := []                    # and of the one playing
var file := ""                  # what plays in its place: our file (its name in sounds/), "" the game's own
var who := 0                    # and our player beside a clip song (0: none), where it was
var who_at := 0.0
var stream = null               # the music player's, and where it was
var pos := 0.0


# false: nothing to play here
func join(runtime, path: String) -> bool:
	rt = runtime
	var got := parse(FileAccess.get_file_as_string(path))
	lights = got[0]
	shows = got[1]
	rt.plog("light shows: %d from %s, %d lights" % [shows.size(), path, lights.size()])
	rec_load(got[2], path)
	for i in got[2]:
		var r: Dictionary = got[2][i]
		if r["frames"] > 0:
			rt.plog("light pattern %d \"%s\": %d frames of %d lights" % [i, r["name"], r["frames"], r["lights"]])
		else:
			rt.plog("light pattern %d \"%s\": not loaded, its steps are dark" % [i, r["name"]])
	_resolve()
	rt.plog("light shows: %d of %d lights on this machine" % [leds.size(), lights.size()])
	for s in shows:
		rt.plog("  show \"%s\" song %s%s" % [s["name"], s["song"] if s["song"] != "" else "(none)",
			", looped" if s["loop"] else ""])
	return not shows.is_empty() and not leds.is_empty()


# by name when a show starts too: a setting turns the order of Dune's and Winchester's speaker LEDs
func _resolve() -> void:
	leds = []
	for k in lights.size():
		var n: int = rt._const_of(rt._Leds, lights[k][3])
		if n >= 0:
			leds.append([k, n])


# only ours off: Barrels of Fun's disable() with its third word true takes the game's own colours below it too
func _back(n: int) -> void:
	rt._led_off(n, PRI, rt.host == "gdtoons")


# the song the game plays; called before pad_modes puts one of ours in its place
func hear() -> void:
	var c: Dictionary = rt.clip_song()      # a game whose songs are clips of one stream
	if not c.is_empty():
		if c["at"] != clip_at:
			clip_at = c["at"]
			began = c["paths"]
		return
	if rt.cm_ours != null and rt.cm_ours.playing:
		return                          # ours is longer than the game's song and plays out
	clip_at = []
	var p = rt._Audio.music_player
	if p == null or not p.playing or p.stream == null:
		if cur >= 0:
			stop("the game stopped its song")
		on = []
		stream = null
		pos = 0.0
		return
	var at: float = p.get_playback_position()
	var again := at < pos
	pos = at
	if p.stream == stream and not again:
		return
	var swapped: bool = p.stream != stream and p.stream.resource_path == ""      # ours, for the song already heard
	stream = p.stream
	if swapped:
		return
	if p.stream.resource_path == "":
		if cur >= 0:
			t0 = Time.get_ticks_msec()      # our file round again
		return
	began = [p.stream.resource_path]


# the show for a song (its keys: a song in layers has several) while the file `played` of ours, picked in music mode
# `mode`, plays in its place ("": the game's own does): the file's own show, else the song's; -1 none
static func find(all: Array, ks: Array, mode: int, played: String) -> int:
	var whole := -1
	var song := -1
	for n in all.size():
		var s: Dictionary = all[n]
		if s["song"] == "" or not s["song"] in ks:
			continue
		if not s["added"]:
			song = n if song < 0 else song
		elif played != "" and s["file"] == played:
			if s["mode"] == mode:
				return n
			if s["mode"] == 0 and whole < 0:
				whole = n
	return whole if whole >= 0 else song


# after pad_modes' swap: what plays now is `played` (rt.snd_on()'s; "": the game's own)
func play(played: String, mode: int, player: int) -> void:
	var going := player != 0 and player == who      # our player goes on: the game's clip under it only moved on
	who = player
	if player != 0:
		var at: float = rt.cm_ours.get_playback_position()
		if going and at < who_at and cur >= 0:
			t0 = Time.get_ticks_msec()              # our file round again
		who_at = at
	if began.is_empty() and played == file:
		return
	if not began.is_empty():
		on = began
	began = []
	file = played
	if not on.is_empty():
		_song(on, played, mode, going)


# a song of the game's began
func _song(paths: Array, played: String, mode: int, going: bool) -> void:
	var ks := paths.map(func(x): return key(x))
	var i := find(shows, ks, mode, played)
	if going and (i < 0 or i == cur):
		return
	var k: String = ks[0] if i < 0 else shows[i]["song"]
	if i < 0 and heard < 12:
		heard += 1
		rt.plog("light shows: the game plays %s, a song no show has" % k)
	if cur >= 0:
		stop("its song played again" if i == cur else "another song began")
	if i >= 0:
		cur = i
		t0 = Time.get_ticks_msec()
		logged = 0
		_resolve()
		rt.plog("light show \"%s\" on: its song started (%s%s)" % [shows[i]["name"], k,
			" as " + played if played != "" else ""])


func stop(why: String) -> void:
	var s: Dictionary = shows[cur]
	cur = -1
	for n in painted:
		_back(n)
	rt.plog("light show \"%s\" over (%s) after %.1f s: %d lights back to the game" % [s["name"], why,
		(Time.get_ticks_msec() - t0) / 1000.0, painted.size()])
	painted = {}


@warning_ignore("integer_division")
func tick() -> void:
	if cur < 0:
		return
	var now := Time.get_ticks_msec()
	if now - last < 20:             # 50 frames a second, as the other makers' runtimes
		return
	last = now
	var el := now - t0
	var s: Dictionary = shows[cur]
	if done(s, el):
		stop("the show's steps ran out")
		return
	var shown := []
	for l in leds:
		var c := show_colour(lights, s, l[0], el)
		if c == GAME:
			if painted.has(l[1]):
				painted.erase(l[1])
				_back(l[1])
			continue
		if painted.get(l[1], -1) != c:
			rt._led_on(l[1], [(c >> 16) & 255, (c >> 8) & 255, c & 255], PRI)
			painted[l[1]] = c
		if shown.size() < 3:
			shown.append("%s #%06x" % [lights[l[0]][3], c])
	if logged < 3 and el / 1000 >= logged:
		logged += 1
		rt.plog("light show \"%s\" %d ms in: %s" % [s["name"], el, ", ".join(shown) if not shown.is_empty() else "game's own"])
