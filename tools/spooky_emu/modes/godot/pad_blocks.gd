# pad_blocks.gd - PAD-2039: modes made of blocks in Looney Tunes (Godot 4.1), the P-ROC interpreter
# (tools/spooky_emu/modes/proc/padblocks_proc.py) and Unity's (unity/PadBlocks.cs) in GDScript.
#
# Build (mkspkmodes.py) writes a blocks mode's program as pad/modes/<mode>.blk beside its .mode file, in the lines
# tools/spooky_emu/modes/spkblocks.py describes. pad_modes.gd loads this script only when a .blk is there:
#
#   var PadBlocks = load(here.path_join("pad_blocks.gd"))
#   m["blocks"] = PadBlocks.parse(text, name)        # a Dictionary: the program and its state ("err" when unreadable)
#   blocks = PadBlocks.new(); blocks.setup(self, all)
#
# and calls it at the game's moments (game_start, ball_start, ball_end, switch, started, ended, any_shot, tick). The
# program reaches the game only through its host (pad_modes.gd's b_* functions: b_now, b_log, b_playing, b_in_game,
# b_can_start, b_start, b_stop, b_award, b_balls, b_player, b_multiball, b_ball_save, b_game_sound, b_file_sound,
# b_music, b_coil, b_paint, b_game_modes, b_redraw), so a stand-in game can drive it too. Same words, same moments and
# the same log lines as the other two. GDScript has no exceptions: a value out of range reads 0 and a block that cannot
# act does nothing, as the others do.
extends RefCounted

const WORDS := ["start", "end", "shot", "anyshot", "switch", "every", "left", "played", "ballend", "drain", "timer",
	"combo", "startm", "endm", "addt", "sett", "setl", "mb", "save", "score", "set", "chg", "if", "gsnd", "lamp",
	"lampoff", "title", "coil", "log", "light", "unlight", "alloff", "fade", "show", "showoff", "sethits",
	"tstart", "tstop", "words", "hud", "ctr", "award", "panel", "snd", "music", "clip",
	"n", "v", "h", "sc", "tot", "sl", "b", "p", "tl", "cc", "cs", "o",
	"cmp", "and", "or", "not", "run", "can", "lit", "stock", "pl", "f",
	"pick", "fx", "gshow", "gauge", "prog", "mopen", "mclose", "pk", "place", "pass",
	"startn", "endn",                   # PAD-2240
	"logn",                             # PAD-2413
	"at",                               # PAD-2392: Try it: this block runs now
	"st", "ap",
	"hold", "hear", "duck",                         # PAD-2367: a setting row of the mode's, its start_all modes played
	"vchg", "vdone", "vres", "vplay", "onadd", "flip",     # PAD-2369
	"drop",                                         # PAD-2691
	"saver", "saveoff", "saved", "saveon",         # PAD-2743
	"dhit",                                         # PAD-2789
	"dst"]                                          # PAD-2748
const WHEN_RUNNING := 0
const WHEN_IDLE := 1
const WHEN_ANY := 2
const OWN_LAMP := "lamp"
const OWN_LIT := "lit"
const SHOWS := 8
# the screen's text lines (as PB's): words, the line under the title, 3 counters, an award and its second line
const LINE_WORDS := 0
const LINE_HUD := 1
const LINE_AWARD := 5
const LINE_AWARD_SUB := 6
# PAD-2133: bvars' resets: 0 each time the mode starts, 1 kept between runs, 2 saved (each player's), 3 saved_all
const R_MODE := 0
const R_KEPT := 1
const R_SAVED := 2
const R_SAVED_ALL := 3

var host = null
var modes := []
var watched := []           # PAD-2392: the modes Try it watches; none on a machine
var every := []             # PAD-2240: every mode, for startn / endn
var played := {}            # "player|game mode name" -> true
var gm_running = null       # null, or {game mode name: true}
var last_balls := -1
var ball_done := false
var ball_no := 0              # PAD-2042: one more at each ball's end
var placing := false          # PAD-2042: a When the game starts one of its modes script runs
var place_pass := false
var place_by := {}            # PAD-2042: the game mode's name -> ours that runs in its place
var place_after := []         # PAD-2042: [{name, go: Callable, m, ball}] the game's modes to start after ours
var polled := 0.0
var painted_at := 0.0
# PAD-2369
const MENUS_MAX := 2
const MENU_ITEMS_MAX := 12
const MENU_ROWS := 6
const HOLD_NONE := 2
var menu = null               # the open menu {m, k, sel, until, held, btn}
var gauge = null              # {m, pips, rgb, lit}
var clip_by = null            # the mode whose clip is over the screen
var coded := []               # PAD-2495: the modes with code of their own (pad_code.gd)
var paused := false           # PAD-2495: the modes' clocks stand still: no tick()
var store = null              # PAD-2133: the SavedStore (saved_store()), when the Saved Progress row is on


static func own_show(s: int) -> String:
	return "show%d" % s


# ============================================================================ text helpers
# A text word (' and the text, percent-encoded UTF-8) -> the text; null when it is not one.
static func untext(tok: String):
	if not tok.begins_with("'"):
		return null
	var s := tok.substr(1)
	var raw := PackedByteArray()
	var i := 0
	while i < s.length():
		if s[i] == "%" and i + 3 <= s.length():
			var hx := s.substr(i + 1, 2)
			if hx.is_valid_hex_number(false):
				raw.append(hx.hex_to_int())
				i += 3
				continue
		raw.append_array(s[i].to_utf8_buffer())
		i += 1
	return raw.get_string_from_utf8()


static func commas(v: int) -> String:
	var s := str(absi(v))
	var out := ""
	while s.length() > 3:
		out = "," + s.substr(s.length() - 3) + out
		s = s.substr(0, s.length() - 3)
	return ("-" if v < 0 else "") + s + out


# PB's pb_num: the text, and the value after it when the block has one
static func with_number(text: String, has: int, v: int) -> String:
	if has == 0:
		return text
	return ("%s %s" % [text, commas(v)]) if text != "" else commas(v)


static func tri(t: float) -> float:
	t -= floor(t)
	return 1.0 - absf(2.0 * t - 1.0)


static func mix(a: int, b: int, f: float) -> int:
	f = clampf(f, 0.0, 1.0)
	var out := 0
	for sh in [16, 8, 0]:
		var ca: int = (a >> sh) & 255
		var cb: int = (b >> sh) & 255
		out |= (int(ca + (cb - ca) * f) & 255) << sh
	return out


static func signed(v: int) -> String:
	return ("+%d" % v) if v >= 0 else ("%d" % v)


# ============================================================================ reading
# A reader over one line's words; the first fault stays in rd["err"] and every read after it gives nothing.
static func _word(rd: Dictionary) -> String:
	if rd["err"] != "":
		return ""
	var t: PackedStringArray = rd["t"]
	if rd["i"] >= t.size():
		rd["err"] = "the line ends too soon"
		return ""
	var w: String = t[rd["i"]]
	rd["i"] += 1
	return w


static func _int(rd: Dictionary) -> int:
	var w := _word(rd)
	if rd["err"] != "":
		return 0
	if not w.is_valid_int():
		rd["err"] = "not a number: '%s'" % w
		return 0
	return w.to_int()


static func _text(rd: Dictionary) -> String:
	var w := _word(rd)
	if rd["err"] != "":
		return ""
	var t = untext(w)
	if t == null:
		rd["err"] = "not a text: '%s'" % w
		return ""
	return t


static func _val(rd: Dictionary):
	var w := _word(rd)
	if rd["err"] != "":
		return null
	if w == "n":
		return ["n", _int(rd)]
	if w in ["v", "h", "tl", "cs", "pk", "st", "vres"]:
		return [w, _int(rd)]
	if w in ["sc", "tot", "sl", "b", "p", "cc", "ap"]:
		return [w]
	if w == "o":
		var op := _int(rd)
		var a = _val(rd)
		var c = _val(rd)
		return ["o", op, a, c]
	rd["err"] = "not a value: '%s'" % w
	return null


static func _cond(rd: Dictionary):
	var w := _word(rd)
	if rd["err"] != "":
		return null
	if w == "cmp":
		var op := _int(rd)
		var a = _val(rd)
		var c = _val(rd)
		return ["cmp", op, a, c]
	if w in ["and", "or"]:
		var x = _cond(rd)
		var y = _cond(rd)
		return [w, x, y]
	if w == "not":
		return ["not", _cond(rd)]
	if w in ["run", "can", "lit", "stock", "f", "vplay", "saveon"]:
		return [w]
	if w == "pl":
		return ["pl", _int(rd)]
	if w == "dst":                      # PAD-2748: up (0), partly down (1) or down (2)?, how many switches, then each: switch, made = down?
		var want := _int(rd)
		var many := _int(rd)
		var of := []
		for _i in range(many):
			if rd["err"] != "":
				return null
			var s := _int(rd)
			of.append([s, _int(rd)])
		return [w, want, of]
	rd["err"] = "not a condition: '%s'" % w
	return null


static func _stmt(rd: Dictionary):
	var w := _word(rd)
	if rd["err"] != "":
		return null
	if w == "at":                       # PAD-2392: the next block's id, in a watched build only
		return [w, _int(rd)]
	if w in ["startm", "endm", "unlight", "alloff", "pass", "saveoff"]:
		return [w]
	if w in ["addt", "sett", "setl", "score", "prog"]:
		return [w, _val(rd)]
	if w in ["mb", "coil", "clip"]:
		var a := _int(rd)
		var c := _int(rd)
		return [w, a, c]
	if w in ["tstop", "showoff", "save", "gsnd", "lampoff", "panel", "snd", "music", "hold", "hear", "duck",
			"mopen", "mclose", "gshow", "flip"]:
		return [w, _int(rd)]
	if w == "drop":                     # PAD-2691: up?, how many coils, then each: coil, made = down?, its switches
		var dup := _int(rd)
		var units := []
		var many := _int(rd)
		for i in range(many):
			if rd["err"] != "":
				return null
			var dc := _int(rd)
			var dis := _int(rd)
			var dn := _int(rd)
			var dsw := []
			for j in range(dn):
				if rd["err"] != "":
					return null
				dsw.append(_int(rd))
			units.append([dc, dis, dsw])
		return [w, dup, units]
	if w in ["set", "chg", "sethits", "tstart"]:
		var k := _int(rd)
		return [w, k, _val(rd)]
	if w == "if":
		var c = _cond(rd)
		var yes = _body(rd)
		var no = _body(rd)
		return ["if", c, yes, no]
	if w == "saver":                    # PAD-2743: seconds, flash ms, grace ms, manual, keep, at most, its lamps
		var out := [w]
		for _i in 6:
			out.append(_int(rd))
		var lamps := []
		for _i in clampi(_int(rd), 0, 8):
			lamps.append(_int(rd))
		out.append(lamps)
		return out
	if w == "lamp":
		var l := _int(rd)
		var rgb := _int(rd)
		return ["lamp", l, rgb, _int(rd)]
	if w == "light":
		var sw := _int(rd)
		var l := _int(rd)
		var rgb := _int(rd)
		return ["light", sw, l, rgb, _int(rd)]
	if w == "fade":
		var l := _int(rd)
		var rgb := _int(rd)
		return ["fade", l, rgb, _int(rd)]
	if w in ["title", "hud"]:
		var t := _text(rd)
		var has := _int(rd)
		return [w, t, has, _val(rd)]
	if w == "words":
		var t := _text(rd)
		var has := _int(rd)
		var v = _val(rd)
		return ["words", t, has, v, _int(rd)]
	if w == "log":
		return ["log", _text(rd)]
	if w == "logn" or w == "onadd":     # PAD-2413: a number, by its name
		var lt = _text(rd)
		return [w, lt, _val(rd)]
	if w == "gauge":                    # PAD-2369: pips, colour, how many are lit
		var pips := _int(rd)
		var rgb := _int(rd)
		return [w, pips, rgb, _val(rd)]
	if w == "startn" or w == "endn":    # PAD-2240: another of your modes, by its file's name
		return [w, _text(rd)]
	if w == "ctr":
		var k := _int(rd)
		var t := _text(rd)
		return ["ctr", k, t, _val(rd)]
	if w == "award":
		var t := _text(rd)
		var has := _int(rd)
		var v = _val(rd)
		var sub := _text(rd)
		return ["award", t, has, v, sub, _int(rd)]
	if w == "show":
		var f := []
		for _i in range(7):
			f.append(_int(rd))
		var ids := []
		if rd["err"] == "":
			if f[6] < 0 or f[6] > 4096:
				rd["err"] = "a show of %d lamps" % f[6]
				return null
			for _i in range(f[6]):
				ids.append(_int(rd))
		return ["show", f[0], f[1], f[2], f[3], f[4], f[5], ids]
	rd["err"] = "a block this runtime does not play: '%s'" % w
	return null


static func _body(rd: Dictionary) -> Array:
	var n := _int(rd)
	if rd["err"] != "":
		return []
	if n < 0 or n > 4096:
		rd["err"] = "a body of %d blocks" % n
		return []
	var out := []
	for _i in range(n):
		var s = _stmt(rd)
		if rd["err"] != "":
			return []
		out.append(s)
	return out


static func _hat(rd: Dictionary):
	var w := _word(rd)
	if rd["err"] != "":
		return null
	if w in ["start", "end", "anyshot", "ballend", "drain", "vdone"]:
		return [w]
	if w in ["switch", "every", "left", "timer", "place", "pick", "saved"]:
		return [w, _int(rd)]
	if w == "vchg":                     # PAD-2369: variable, test (0 any, 1 is), value, when
		var i := _int(rd)
		var test := _int(rd)
		var v := _int(rd)
		return [w, i, test, v, _int(rd)]
	if w in ["shot", "played"]:
		var a := _int(rd)
		return [w, a, _int(rd)]
	if w == "dhit":                     # PAD-2789: when, how many switches, then each: switch, made = down?
		var dwh := _int(rd)
		var many := _int(rd)
		var hits := []
		for _i in range(many):
			if rd["err"] != "":
				return null
			var hsw := _int(rd)
			if _int(rd) == 1:
				hits.append(hsw)
		return [w, dwh, hits]
	if w == "combo":
		var c := _int(rd)
		var ms := _int(rd)
		var wh := _int(rd)
		var n := _int(rd)
		if rd["err"] != "":
			return null
		if n < 0 or n > 4096:
			rd["err"] = "a combo of %d steps" % n
			return null
		var steps := []
		for _i in range(n):
			var k := _int(rd)
			if rd["err"] != "" or k < 0 or k > 4096:
				if rd["err"] == "":
					rd["err"] = "a combo step of %d switches" % k
				return null
			var step := []
			for _j in range(k):
				step.append(_int(rd))
			steps.append(step)
		return ["combo", c, ms, wh, steps]
	rd["err"] = "a When block this runtime does not play: '%s'" % w
	return null


# ============================================================================ the program
# One mode's blocks: what its .blk says, and its state in the game. "err" is not "" when it cannot be read.
static func parse(text: String, name: String = "mode") -> Dictionary:
	var b := {"name": name, "err": "", "kept": [], "reset": [], "start": [], "skey": {}, "sv_p": -9, "sv_stamp": 0, "sv_last": {},
		"ntimers": 0, "files": [], "stock": [],
		"names": {"bsw": [], "blamp": [], "bcoil": [], "bsnd": [], "bgm": [], "bset": [], "bgshow": []}, "scripts": [], "ncombos": 0,
		"menus": [], "buttons": [], "watching": false}
	var n := 0
	for line in text.replace("\t", " ").split("\n"):
		n += 1
		var toks := line.strip_edges().split(" ", false)
		if toks.is_empty() or toks[0].begins_with("#"):
			continue
		var rest := toks.slice(1)
		var rd := {"t": rest, "i": 0, "err": ""}
		var head: String = toks[0]
		if head == "bwatch":               # PAD-2392: Try it's build: how many blocks, and the watch file's name
			var count := _int(rd)
			var key := _word(rd)
			if rd["err"] == "" and count > 0 and count <= 65536 and key.is_valid_filename():
				b["watch"] = {"n": count, "key": key, "hits": PackedInt32Array(), "last": 0, "seq": 0, "said": 1000,
					"sum": 0, "path": ""}
				b["watch"]["hits"].resize(count)
		elif head == "bvars":
			var kept := []
			var reset := []                # PAD-2133: each variable's 0-3 (R_*)
			for w in rest:
				var r: int = w.to_int() if w in ["0", "1", "2", "3"] else R_KEPT
				reset.append(r)
				kept.append(r != R_MODE)
			b["kept"] = kept
			b["reset"] = reset
		elif head == "bstart":                # PAD-2266: where each variable starts
			var start := []
			while rd["err"] == "" and rd["i"] < rest.size():
				start.append(_int(rd))
			b["start"] = start
		elif head == "bsave":                 # PAD-2133: <variable> <key>
			var i := _int(rd)
			var k: String = rest[1] if rest.size() > 1 else ""
			if rd["err"] == "" and (i < 0 or not SavedStore.key_ok(k)):
				rd["err"] = "bsave wants <variable> <key>"
			if rd["err"] == "":
				b["skey"][i] = k
		elif head == "btimers":
			b["ntimers"] = maxi(0, _int(rd))
		elif head == "bfile":
			b["files"].append(_text(rd))
		elif head == "bbuttons":              # PAD-2369: left, right, Action: places in bsw
			var left := _int(rd)
			var right := _int(rd)
			b["buttons"] = [left, right, _int(rd)]
		elif head == "bmenu":
			var mn := _menu(rd)
			if rd["err"] == "" and b["menus"].size() >= MENUS_MAX:
				rd["err"] = "%d menus at most" % MENUS_MAX
			b["menus"].append(mn)
		elif b["names"].has(head):
			var lst := []
			for w in rest:
				var t = untext(w)
				if t == null:
					rd["err"] = "not a text: '%s'" % w
					break
				lst.append(t)
			b["names"][head] = lst
		elif head == "bstock":
			var lst := []
			for w in rest:
				if not w.is_valid_int():
					rd["err"] = "not a number: '%s'" % w
					break
				lst.append(w.to_int())
			b["stock"] = lst
		elif head == "bs":
			var hat = _hat(rd)
			var body := _body(rd) if rd["err"] == "" else []
			if rd["err"] == "" and rd["i"] != rest.size():
				rd["err"] = "%d words left over" % (rest.size() - rd["i"])
			if rd["err"] == "":
				b["scripts"].append([hat, body])
		else:
			rd["err"] = "an unknown line '%s'" % head
		if rd["err"] != "":
			b["err"] = "line %d: %s" % [n, rd["err"]]
			return b
	var nc := 0
	for sc in b["scripts"]:
		if sc[0][0] == "combo":
			nc = maxi(nc, sc[0][1] + 1)
		elif sc[0][0] == "vchg":
			b["watching"] = true
	b["ncombos"] = nc
	clear_game(b)
	return b


# PAD-2369: bmenu <hold> <default> <seconds> <colour> <n> <title> <item>...
static func _menu(rd: Dictionary) -> Dictionary:
	var m := {"hold": _int(rd), "sel": _int(rd), "secs": clampi(_int(rd), 3, 60), "rgb": _int(rd) & 0xffffff}
	var n := _int(rd)
	if rd["err"] == "" and (n < 1 or n > MENU_ITEMS_MAX):
		rd["err"] = "a menu of %d choices" % n
	m["title"] = _text(rd)
	m["items"] = []
	if rd["err"] == "":
		for _i in range(n):
			m["items"].append(_text(rd))
	return m


# PAD-2266: where a variable starts (bstart; none: 0).
static func start_of(b: Dictionary, i: int) -> int:
	return b["start"][i] if i < b["start"].size() else 0


# A new game: every variable where it starts, nothing lit, no timer, nothing held.
static func clear_game(b: Dictionary) -> void:
	var v := []
	for i in range(b["kept"].size()):
		v.append(start_of(b, i))
	b["var"] = v
	b["sv_p"] = -9                  # PAD-2133: its saved values read again
	var te := []
	te.resize(b["ntimers"])
	te.fill(0.0)
	b["t_end"] = te
	var cs := []
	cs.resize(b["ncombos"])
	cs.fill(0)
	b["cstep"] = cs
	var ca := []
	ca.resize(b["ncombos"])
	ca.fill(0.0)
	b["cat"] = ca
	b["chain"] = 0
	b["lit"] = null                 # [switch, lamp, rgb, blink]
	b["shows"] = {}                 # s -> {fx, c1, c2, ms, size, ids, t0, run}
	b["held"] = {}                  # lamp -> {owner, run, rgb, blink, fade}
	b["painted"] = {}
	b["hits"] = {}
	b["every_next"] = {}
	b["left_done"] = {}
	b["lines"] = {}
	b["award_until"] = 0.0
	b["prog"] = null
	b["panel_on"] = true
	b["ending"] = false
	b["depth"] = 0
	b["last"] = v.duplicate()       # PAD-2369: each variable at the last look; each menu's last choice
	var pk := []
	pk.resize(b["menus"].size())
	pk.fill(0)
	b["picked"] = pk
	b["vres"] = [0, 0, 0]           # the last video mode: won, score, paid
	b["flip_off"] = false
	b["gshows"] = {}                # name -> {on: Callable, stop: Callable, t0}


static func name_of(b: Dictionary, table: String, i: int):
	var lst: Array = b["names"][table]
	return lst[i] if i >= 0 and i < lst.size() else null


# ============================================================================ playing it
# Every blocks mode of the folder (the modes whose "blocks" is a program), played over the host.
func setup(h, all_modes: Array) -> void:
	host = h
	modes = []
	watched = []
	every = all_modes
	for m in all_modes:
		if m.get("blocks") != null:
			modes.append(m)
	coded = modes.filter(func(x): return x.get("code_run") != null)
	for m in coded:
		m["code_run"].attach(self)
	_watch_ready()


# ------------------------------------------------------------ PAD-2495: a mode's own code, at the same moments
static func _whose(m: Dictionary) -> String:
	return "its code" if m.get("code_run") != null else "its blocks"


func code(m: Dictionary, what: String, args: Array = []):
	var c = m.get("code_run")
	return c.run(what, args) if c != null else null


# A hit while m runs, before the form sees it -> whether its code took it (or ended the mode).
func shot(m: Dictionary, name: String) -> bool:
	var c = m.get("code_run")
	if c == null:
		return false
	var hits: Dictionary = m["blocks"]["hits"]
	var k: int = c.api._at("bsw", name)
	hits[k] = hits.get(k, 0) + 1
	var got = c.run("shot", [name])
	return (got is bool and got) or not m["running"]


func code_tick(now: float, in_game: bool) -> void:
	for m in coded:
		var c = m["code_run"]
		if in_game and now >= c.next_always:
			c.next_always = now + 0.095
			c.run("always")
		if m["running"] and not paused and menu == null and now >= c.next_tick:
			c.next_tick = now + 0.095
			c.run("tick")


func code_place(m: Dictionary, name: String) -> bool:
	var c = m.get("code_run")
	return c != null and c.off == "" and c.place_of.any(func(n): return n.to_lower() == name.to_lower())


# ------------------------------------------------------------ a walk
func run(m: Dictionary, body: Array) -> void:
	var b: Dictionary = m["blocks"]
	if b["depth"] > 8:
		host.b_log("%s: blocks run inside each other too deep: left" % m["name"])
		return
	b["depth"] += 1
	for s in body:
		stmt(m, s)
	b["depth"] -= 1


func hat(m: Dictionary, kind: String) -> void:
	for sc in m["blocks"]["scripts"]:
		if sc[0][0] == kind:
			run(m, sc[1])


func val(m: Dictionary, v) -> int:
	if v == null:
		return 0
	var b: Dictionary = m["blocks"]
	var w: String = v[0]
	if w == "n":
		return v[1]
	if w == "v":
		return b["var"][v[1]] if v[1] >= 0 and v[1] < b["var"].size() else 0
	if w == "h":
		return b["hits"].get(v[1], 0)
	if w == "sc":
		return int(m.get("made", 0))
	if w == "tot":
		return int(m.get("total", 0))
	if w == "sl":
		if not m["running"] or m["seconds"] <= 0:
			return 0
		return maxi(0, int(ceil(float(m["left"]) - 1e-6)))
	if w == "b":
		return maxi(1, host.b_balls())
	if w == "p":
		return host.b_player()
	if w == "tl":
		var k: int = v[1]
		if k < 0 or k >= b["t_end"].size() or b["t_end"][k] == 0.0:
			return 0
		return maxi(0, int((b["t_end"][k] - host.b_now()) * 1000.0))
	if w == "cc":
		return b["chain"]
	if w == "st":      # PAD-2367
		return host.b_setting(m, name_of(b, "bset", v[1]))
	if w == "ap":
		return host.b_all_played(m)
	if w == "pk":      # PAD-2369
		return b["picked"][v[1]] if v[1] >= 0 and v[1] < b["picked"].size() else 0
	if w == "vres":
		return b["vres"][v[1]] if v[1] >= 0 and v[1] < 3 else 0
	if w == "cs":
		return b["cstep"][v[1]] if v[1] >= 0 and v[1] < b["cstep"].size() else 0
	if w == "o":
		var a := val(m, v[2])
		var c := val(m, v[3])
		match int(v[1]):
			0:
				return a + c
			1:
				return a - c
			2:
				return a * c
			3:
				if c == 0:
					return 0
				return -a if c == -1 else a / c
			4:                          # PAD-2267: bits
				return a & c
			5:
				return a | c
			6:
				return a ^ c
			7:
				return a & ~c
			8:                          # a product: Godot refuses to shift a number below 0
				return a * (1 << c) if c >= 0 and c < 64 else 0
			9:
				if c < 0 or c > 63:
					return 0
				return a >> c if a >= 0 else ~(~a >> c)
		return 0
	return 0


func cond(m: Dictionary, c) -> bool:
	if c == null:
		return false
	var b: Dictionary = m["blocks"]
	var w: String = c[0]
	if w == "cmp":
		var a := val(m, c[2])
		var d := val(m, c[3])
		match int(c[1]):
			0:
				return a < d
			1:
				return a <= d
			2:
				return a == d
			3:
				return a != d
			4:
				return a >= d
			5:
				return a > d
		return false
	if w == "and":
		var x := cond(m, c[1])
		var y := cond(m, c[2])
		return x and y
	if w == "or":
		var x := cond(m, c[1])
		var y := cond(m, c[2])
		return x or y
	if w == "not":
		return not cond(m, c[1])
	if w == "run":
		return bool(m["running"])
	if w == "can":
		return not m["running"] and host.b_can_start(m)
	if w == "vplay":
		return host.b_video_playing()
	if w == "saveon":                   # PAD-2743
		return save_lit()
	if w == "dst":                      # PAD-2748
		return drop_state(m, c[2]) == int(c[1])
	if w == "lit":
		return b["lit"] != null
	if w == "stock":
		var on: Array = host.b_game_modes()
		var hit := []
		for g in b["stock"]:
			var n = name_of(b, "bgm", g)
			if n != null and n in on and not (n in hit):
				hit.append(n)
		hit.sort()
		if not hit.is_empty():
			host.b_log("%s: the game's %s running" % [m["name"], ", ".join(PackedStringArray(hit))])
		return not hit.is_empty()
	if w == "pl":
		var n = name_of(b, "bgm", c[1])
		return played.has("%d|%s" % [host.b_player(), n])
	return false


func line(m: Dictionary, k: int, text: String, rgb: int = 0xffffff) -> void:
	var b: Dictionary = m["blocks"]
	if text != "":
		b["lines"][k] = [text, rgb]
	else:
		b["lines"].erase(k)
	host.b_redraw()


func stmt(m: Dictionary, s: Array) -> void:
	var b: Dictionary = m["blocks"]
	var h = host
	var w: String = s[0]
	if w == "at":
		watch_at(m, s[1])
		return
	var now: float = h.b_now()
	if w == "startm":
		if not m["running"] and not b["ending"] and h.b_playing() and h.b_can_start(m):
			h.b_start(m, _whose(m))
	elif w == "endm":
		if m["running"]:
			h.b_stop(m, _whose(m))
	elif w == "startn" or w == "endn":  # PAD-2240: another of your modes
		var o = null
		for x in every:
			if str(x.get("file", "")).trim_suffix(".mode") == s[1]:
				o = x
				break
		if o == null:
			h.b_log("%s asks for the mode %s: no such mode" % [m["name"], s[1]])
		elif w == "endn":
			if o["running"]:
				h.b_log("%s ends the mode %s" % [m["name"], o["name"]])
				h.b_stop(o, "another mode")
		elif not o["running"]:
			if h.b_playing() and h.b_can_start(o):
				h.b_log("%s starts the mode %s" % [m["name"], o["name"]])
				h.b_start(o, "another mode")
			else:
				h.b_log("%s asks the mode %s to start: it cannot start now" % [m["name"], o["name"]])
	elif w == "pass":                   # PAD-2042: Let the game's mode run
		if placing:
			place_pass = true
		else:
			h.b_log("%s: Let the game's mode run outside a When the game starts one of its modes script: ignored" % m["name"])
	elif w == "addt":
		var v := val(m, s[1])
		if m["running"] and m["seconds"] > 0:
			m["left"] = maxf(0.0, float(m["left"]) + v)
			if v > 0:
				b["left_done"].clear()
			h.b_log("%s: %s s, %d left" % [m["name"], signed(v), int(m["left"])])
			h.b_redraw()
	elif w == "sett" or w == "setl":
		var v := val(m, s[1])
		if m["running"] and (w == "sett" or m["seconds"] <= 0 or float(m["left"]) < v):
			m["left"] = float(maxi(0, v))
			m["seconds"] = maxi(int(m["seconds"]), 1)
			b["left_done"].clear()
			h.b_log("%s: %d s left" % [m["name"], v])
			h.b_redraw()
	elif w == "mb":
		h.b_multiball(m, s[1], s[2])
	elif w == "hold":      # PAD-2367
		h.b_hold(m, s[1] != 0)
	elif w == "hear":
		h.b_heard(m, s[1] != 0)
	elif w == "duck":
		h.b_duck(m, s[1])
	elif w == "saver":     # PAD-2743
		save_start(m, s)
	elif w == "saveoff":
		save_stop(m)
	elif w == "save":
		if s[1] > 0:
			h.b_ball_save(m, s[1])
	elif w == "score":
		var v := val(m, s[1])
		if v > 0:
			var got: int = h.b_award(v)
			if m["running"]:
				m["total"] += got
			h.b_log("%s: %s scored %d" % [m["name"], _whose(m), got])
			h.b_redraw()
	elif w == "set" or w == "chg":
		var v := val(m, s[2])
		if s[1] >= 0 and s[1] < b["var"].size():
			b["var"][s[1]] = v if w == "set" else b["var"][s[1]] + v
	elif w == "if":
		run(m, s[2] if cond(m, s[1]) else s[3])
	elif w == "gsnd":
		var n = name_of(b, "bsnd", s[1])
		if n != null and n != "":
			h.b_game_sound(m, n)
	elif w == "snd":
		if s[1] >= 0 and s[1] < b["files"].size():
			h.b_file_sound(m, b["files"][s[1]])
	elif w == "music":
		if m["running"]:
			h.b_music(m, b["files"][s[1]] if s[1] >= 0 and s[1] < b["files"].size() else "")
	elif w == "lamp":
		take(m, s[1], OWN_LAMP, s[2], s[3])
	elif w == "lampoff":
		give(m, s[1])
	elif w == "fade":
		var held = take(m, s[1], OWN_LAMP)
		if held != null:
			held["fade"] = [held["rgb"] if held["rgb"] != null else 0, s[2], now, now + maxi(1, s[3]) / 1000.0]
			held["blink"] = 0
	elif w == "light":
		var lamp: int = s[2]
		if b["lit"] != null and b["lit"][1] != lamp:
			give(m, -1, OWN_LIT)
		b["lit"] = [s[1], lamp, s[3], s[4]]
		if not m["running"]:
			take(m, lamp, OWN_LIT, s[3], s[4], 0)
		h.b_log("%s lit to start at %s (lamp %s)" % [m["name"], name_of(b, "bsw", s[1]), name_of(b, "blamp", lamp)])
	elif w == "unlight":
		if b["lit"] != null:
			b["lit"] = null
			give(m, -1, OWN_LIT)
			h.b_log("%s no longer lit" % m["name"])
	elif w == "alloff":
		b["shows"].clear()
		for k in b["held"].keys():
			if b["held"].has(k) and b["held"][k]["owner"] != OWN_LIT:
				give(m, k)
		h.b_log("%s: lights off" % m["name"])
	elif w == "show":
		var sh: int = s[1]
		if sh >= 0 and sh < SHOWS:
			give(m, -1, own_show(sh))
			var got := []
			for i in s[7]:
				if take(m, i, own_show(sh), 0) != null:
					got.append(i)
			b["shows"][sh] = {"fx": s[2], "c1": s[3], "c2": s[4], "ms": maxi(50, s[5]), "size": maxi(1, s[6]),
				"ids": got, "t0": now, "run": bool(m["running"])}
			h.b_log("%s: light show %d, effect %d on %d lamps" % [m["name"], sh + 1, s[2], got.size()])
	elif w == "showoff":
		if b["shows"].has(s[1]):
			b["shows"].erase(s[1])
			give(m, -1, own_show(s[1]))
	elif w == "sethits":
		b["hits"][s[1]] = val(m, s[2])
	elif w == "tstart":
		var ms := val(m, s[2])
		if s[1] >= 0 and s[1] < b["t_end"].size():
			b["t_end"][s[1]] = now + maxi(1, ms) / 1000.0
	elif w == "tstop":
		if s[1] >= 0 and s[1] < b["t_end"].size():
			b["t_end"][s[1]] = 0.0
	elif w == "title":
		m["title"] = with_number(s[1], s[2], val(m, s[3]))
		h.b_redraw()
	elif w == "words":
		var t := with_number(s[1], s[2], val(m, s[3]))
		line(m, LINE_WORDS, t, s[4])
		h.b_log("%s: words \"%s\"" % [m["name"], t])
	elif w == "hud":
		var t := with_number(s[1], s[2], val(m, s[3]))
		line(m, LINE_HUD, t)
		h.b_log("%s: screen text \"%s\"" % [m["name"], t])
	elif w == "ctr":
		if s[1] >= 1 and s[1] <= 3:
			line(m, 1 + s[1], with_number(s[2], 1, val(m, s[3])))
	elif w == "award":
		var t := with_number(s[1], s[2], val(m, s[3]))
		line(m, LINE_AWARD, t, 0xffd000)
		line(m, LINE_AWARD_SUB, s[4])
		b["award_until"] = now + s[5] / 1000.0
		h.b_log("%s: award \"%s\" \"%s\" for %d ms" % [m["name"], t, s[4], s[5]])
	elif w == "panel":
		b["panel_on"] = s[1] != 0
		h.b_log("%s: the panel %s" % [m["name"], "shown" if s[1] != 0 else "hidden"])
		h.b_redraw()
	elif w == "prog":
		b["prog"] = val(m, s[1])
		h.b_log("%s: the panel shows %d" % [m["name"], b["prog"]])
		h.b_redraw()
	elif w == "coil":
		var n = name_of(b, "bcoil", s[1])
		if n != null and n != "":
			h.b_coil(m, n, s[2])
	elif w == "drop":                   # PAD-2691
		for u in s[2]:
			var dn = name_of(b, "bcoil", u[0])
			if dn != null and dn != "":
				var sws := []
				for k in u[2]:
					sws.append(name_of(b, "bsw", k))
				drop_ask(m, s[1] != 0, dn, u[1] != 0, sws)
	elif w == "log":
		h.b_log("%s says: %s" % [m["name"], s[1]])
	elif w == "logn":
		h.b_log("%s says: %s = %d" % [m["name"], s[1], val(m, s[2])])
	elif w == "onadd":                  # PAD-2369
		var v := val(m, s[2])
		if v > 0 and s[1] != "":
			h.b_online_add(m, s[1], v)
	elif w == "flip":
		var off: bool = s[1] == 0 and not b["ending"]
		if off != b["flip_off"]:
			b["flip_off"] = off
			h.b_log("%s: the flippers %s" % [m["name"], "off" if off else "back on"])
			h.b_flippers()
	elif w == "gauge":
		if not b["ending"]:
			var pips := clampi(s[1], 1, 12)
			gauge = {"m": m, "pips": pips, "rgb": s[2] & 0xffffff, "lit": clampi(val(m, s[3]), 0, pips)}
			h.b_redraw()
	elif w == "mopen":
		if not b["ending"]:
			menu_open(m, s[1])
	elif w == "mclose":
		if menu != null and is_same(menu["m"], m) and menu["k"] == s[1]:
			h.b_log("%s: menu %d closed" % [m["name"], s[1] + 1])
			menu_end()
	elif w == "clip":
		if s[1] < 0 or s[1] >= b["files"].size():
			clip_off(m)
		elif not b["ending"]:
			clip_by = m
			h.b_log("%s: clip %s over the screen, %s" % [m["name"], b["files"][s[1]], "looping" if s[2] != 0 else "once"])
			h.b_clip(m, b["files"][s[1]], s[2] != 0)
	elif w == "gshow":
		var n = name_of(b, "bgshow", s[1])
		if n != null and not b["ending"]:
			game_show(m, n)


# ------------------------------------------------------------ PAD-2369: menus, the gauge, clips, the flippers
# The game's own light show, once, from its start; the lamps go back to the game when it is over.
func game_show(m: Dictionary, name: String) -> void:
	var b: Dictionary = m["blocks"]
	if b["gshows"].has(name):
		var old: Dictionary = b["gshows"][name]
		b["gshows"].erase(name)
		old["stop"].call()
	var got: Dictionary = host.b_game_show(m, name)
	if got.get("why", "") != "":
		host.b_log("%s: the game's light show %s did not start: %s" % [m["name"], name, got["why"]])
		return
	got["t0"] = host.b_now()
	b["gshows"][name] = got
	host.b_log("%s: the game's light show %s started" % [m["name"], name])


func game_shows_tick(m: Dictionary, now: float) -> void:
	var gs: Dictionary = m["blocks"]["gshows"]
	for name in gs.keys():
		if not gs[name]["on"].call():
			host.b_log("%s: the game's light show %s over, %d ms" % [m["name"], name, int((now - gs[name]["t0"]) * 1000.0)])
			gs.erase(name)


func game_shows_off(m: Dictionary) -> void:
	var gs: Dictionary = m["blocks"]["gshows"]
	for name in gs.keys():
		var it: Dictionary = gs[name]
		gs.erase(name)
		it["stop"].call()
		host.b_log("%s: the game's light show %s stopped" % [m["name"], name])


# What the mode has on the screen, and the flippers, given back.
func let_go(m: Dictionary) -> void:
	var b: Dictionary = m["blocks"]
	if menu != null and is_same(menu["m"], m) and menu["k"] >= 0:
		host.b_log("%s: menu %d closed" % [m["name"], menu["k"] + 1])
		menu_end()
	if gauge != null and is_same(gauge["m"], m):
		gauge = null
		host.b_redraw()
	clip_off(m)
	if b["flip_off"]:
		b["flip_off"] = false
		host.b_log("%s: the flippers back on" % m["name"])
		host.b_flippers()


func clip_off(m) -> void:
	if m == null or clip_by == null or not is_same(clip_by, m):
		return
	clip_by = null
	host.b_clip(m, "", false)
	host.b_log("%s: the clip off" % m["name"])
	host.b_redraw()


# A clip played once has played.
func clip_over() -> void:
	clip_off(clip_by)


# Whether a mode of ours wants the flippers off now.
func flippers_off() -> bool:
	if menu != null and menu["held"]:
		return true
	for m in modes:
		if m["blocks"]["flip_off"]:
			return true
	return false


func menu_open(m: Dictionary, k: int) -> void:
	var b: Dictionary = m["blocks"]
	if k < 0 or k >= b["menus"].size():
		return
	var no := ""
	if menu != null:
		no = "another is open"
	elif host.b_video_playing():
		no = "a video mode is playing"
	elif not host.b_playing():
		no = "no ball is in play"
	if no != "":
		host.b_log("%s: menu %d not opened: %s" % [m["name"], k + 1, no])
		return
	var btn := []
	for i in b["buttons"]:
		btn.append(name_of(b, "bsw", i))
	if btn.size() != 3 or null in btn:
		host.b_log("%s: no buttons for a menu" % m["name"])
		return
	var d: Dictionary = b["menus"][k]
	var n: int = d["items"].size()
	var held: bool = d["hold"] != HOLD_NONE
	menu = {"m": m, "k": k, "sel": clampi(d["sel"] - 1, 0, n - 1), "btn": btn, "until": host.b_now() + d["secs"], "held": held}
	host.b_log("%s: menu %d \"%s\" open, %d choice(s), %s" % [m["name"], k + 1, d["title"], n,
		"the ball held (the flippers and coils off)" if held else "the flippers still flip"])
	if held:
		host.b_menu_hold(m, true)
		host.b_flippers()
	host.b_redraw()


# PAD-2493: the list a start shot opens (starts_on = select). It is no mode's: k is -1, and done gets the place picked.
func list_open(m: Dictionary, title: String, items: Array, rgb: int, btn: Array, secs: float, held: bool, done: Callable,
		heads := []) -> void:
	menu = {"m": m, "k": -1, "sel": 0, "btn": btn, "until": host.b_now() + secs, "held": held,
		"d": {"title": title, "items": items, "rgb": rgb}, "done": done, "heads": heads}
	if held:
		host.b_menu_hold(m, true)
		host.b_flippers()
	host.b_redraw()


func list_close(why: String) -> void:
	if menu != null and menu["k"] < 0:
		host.b_log("%s: closed, nothing picked (%s)" % ["mode list" if menu["heads"].is_empty() else "character list", why])
		menu_end()


func menu_of(mn: Dictionary) -> Dictionary:
	return mn["d"] if mn["k"] < 0 else mn["m"]["blocks"]["menus"][mn["k"]]


func menu_end() -> void:
	var mn: Dictionary = menu
	menu = null
	if mn["held"]:
		host.b_menu_hold(mn["m"], false)
		host.b_flippers()
	host.b_redraw()


func menu_pick() -> void:
	var mn: Dictionary = menu
	if mn["k"] < 0:
		menu_end()
		mn["done"].call(mn["sel"])
		return
	var m: Dictionary = mn["m"]
	var b: Dictionary = m["blocks"]
	b["picked"][mn["k"]] = mn["sel"] + 1
	host.b_log("%s: menu %d: picked %d \"%s\"" % [m["name"], mn["k"] + 1, mn["sel"] + 1, b["menus"][mn["k"]]["items"][mn["sel"]]])
	menu_end()
	for sc in b["scripts"]:
		if sc[0][0] == "pick" and sc[0][1] == mn["k"]:
			run(m, sc[1])


# A switch made while a menu is open: true when it is one of the menu's buttons (no shot, combo or start of ours).
func menu_down(name: String) -> bool:
	if menu == null:
		return false
	var at: int = menu["btn"].find(name)
	if at < 0:
		return false
	if at == 2:
		menu_pick()
	else:
		var n: int = menu_of(menu)["items"].size()
		menu["sel"] = (menu["sel"] + (1 if at == 1 else n - 1)) % n
		host.b_redraw()
	return true


func menu_tick(now: float) -> void:
	if menu == null:
		return
	var what: String = ("mode list" if menu["heads"].is_empty() else "character list") if menu["k"] < 0 else "%s: menu %d" % [menu["m"]["name"], menu["k"] + 1]
	if host.b_video_playing():
		host.b_log("%s closed: a video mode plays" % what)
		menu_end()
	elif now >= menu["until"]:
		host.b_log("%s: the menu's time ran out" % what)
		menu_pick()


# What the open menu shows now, or null: {title, rgb, secs, rows: [[text, chosen], ...]}
func menu_view():
	if menu == null:
		return null
	var d: Dictionary = menu_of(menu)
	var n: int = d["items"].size()
	var sel: int = menu["sel"]
	var top := maxi(0, mini(sel - 3, n - MENU_ROWS))
	var rows := []
	for i in range(top, mini(n, top + MENU_ROWS)):
		rows.append([d["items"][i], i == sel])
	var heads: Array = menu.get("heads", [])      # PAD-2496: a heading for each row
	return {"title": d["title"] if heads.is_empty() else heads[sel], "rgb": d["rgb"], "secs": maxi(0, ceili(menu["until"] - host.b_now())), "rows": rows}


# A video mode of this mode's was played to its end: its result, then the mode's When blocks for it.
func video_done(m: Dictionary, won: bool, score: int, paid: int) -> void:
	if m.get("blocks") == null:
		return
	m["blocks"]["vres"] = [1 if won else 0, score, paid]
	host.b_log("%s: its video mode is over: %s, score %d, paid %d" % [m["name"], "won" if won else "lost", score, paid])
	hat(m, "vdone")


# When a variable changes: every change since the last look, then the scripts.
func var_changes(m: Dictionary, up: bool) -> void:
	var b: Dictionary = m["blocks"]
	if not b["watching"]:
		return
	var was: Array = b["last"]
	var v: Array = b["var"].duplicate()
	b["last"] = v
	if not up:
		return
	var ran: bool = m["running"]
	var hits := []
	for sc in b["scripts"]:
		var hh: Array = sc[0]
		if hh[0] != "vchg" or hh[1] < 0 or hh[1] >= was.size() or was[hh[1]] == v[hh[1]]:
			continue
		if (hh[2] == 0 or v[hh[1]] == hh[3]) and _when(hh[4], ran):
			hits.append(sc)
	for sc in hits:
		run(m, sc[1])


# ------------------------------------------------------------ lamps
# rgb -1: keep the colour it has; run -1: the mode's running decides
func take(m: Dictionary, lamp: int, owner: String, rgb: int = -1, blink: int = 0, run: int = -1):
	var b: Dictionary = m["blocks"]
	if name_of(b, "blamp", lamp) == null:
		return null
	if not b["held"].has(lamp):
		b["held"][lamp] = {"rgb": null}
	var held: Dictionary = b["held"][lamp]
	held["owner"] = owner
	held["run"] = bool(m["running"]) if run < 0 else run != 0
	held["fade"] = null
	if rgb >= 0:
		held["rgb"] = rgb
		held["blink"] = blink
	if not held.has("blink"):
		held["blink"] = 0
	paint_one(m, lamp, held, host.b_now())
	return held


# lamp -1: every lamp; owner "": any owner
func give(m: Dictionary, lamp: int = -1, owner: String = "", run_only: bool = false) -> void:
	var b: Dictionary = m["blocks"]
	for k in b["held"].keys():
		var v: Dictionary = b["held"][k]
		if (lamp >= 0 and k != lamp) or (owner != "" and v["owner"] != owner) or (run_only and not v["run"]):
			continue
		b["held"].erase(k)
		if b["painted"].has(k):
			b["painted"].erase(k)
			host.b_paint(name_of(b, "blamp", k), -1)


func paint_one(m: Dictionary, k: int, v: Dictionary, now: float) -> void:
	var b: Dictionary = m["blocks"]
	var rgb: int = v["rgb"] if v.get("rgb") != null else 0
	var f = v.get("fade")
	if f != null:
		rgb = mix(f[0], f[1], (now - f[2]) / (f[3] - f[2]) if f[3] > f[2] else 1.0)
		if now >= f[3]:
			v["fade"] = null
			v["rgb"] = f[1]
			rgb = f[1]
	if v.get("blink", 0) != 0 and int(now * v["blink"] * 2) % 2 != 0:
		rgb = 0
	if b["painted"].get(k, -2) != rgb:
		b["painted"][k] = rgb
		host.b_paint(name_of(b, "blamp", k), rgb)


func paint_shows(m: Dictionary, now: float) -> void:
	var b: Dictionary = m["blocks"]
	for s in b["shows"].keys():
		var w: Dictionary = b["shows"][s]
		var t: float = (now - w["t0"]) * 1000.0 / w["ms"]
		t -= floor(t)
		var ids: Array = w["ids"]
		var n := ids.size()
		var cnt := int(t * (n + 1))
		for k in range(n):
			var lamp: int = ids[k]
			var c: int = w["c2"]
			var fx: int = w["fx"]
			if fx == 0:
				c = 0
			elif fx == 1:
				c = w["c1"]
			elif fx == 2:
				var head := int(t * n)
				if posmod(head - k, n) < w["size"]:
					c = w["c1"]
			elif fx == 3:
				c = mix(w["c2"], w["c1"], tri(t - float(k) / n))
			elif fx == 4:
				c = w["c1"] if k < cnt else w["c2"]
			elif fx == 5:
				c = w["c1"] if k < n - cnt else w["c2"]
			elif fx == 6:
				c = mix(w["c2"], w["c1"], tri(t))
			var held = b["held"].get(lamp)
			if held != null and held["owner"] == own_show(s):
				held["rgb"] = c
				held["blink"] = 0


# ------------------------------------------------------------ the runtime's moments
# The mode starts: what was its last run starts again, then its start scripts.
func started(m: Dictionary) -> void:
	var b: Dictionary = m["blocks"]
	var now: float = host.b_now()
	for i in range(b["var"].size()):
		if not b["kept"][i]:
			b["var"][i] = start_of(b, i)
			b["last"][i] = b["var"][i]
	b["hits"].clear()
	b["left_done"].clear()
	b["every_next"] = {}
	var i := 0
	for sc in b["scripts"]:
		if sc[0][0] == "every":
			b["every_next"][i] = now + sc[0][1] / 1000.0
		i += 1
	b["prog"] = null
	b["panel_on"] = true
	if b["lit"] != null:
		b["lit"] = null
		give(m, -1, OWN_LIT)
	hat(m, "start")
	if m.get("code_run") != null:
		m["code_run"].api._t0 = now
		m["code_run"].next_tick = now + 0.1
		code(m, "start")


# The mode ends: its end scripts, then what it took while it ran goes back.
func ended(m: Dictionary, why: String = "") -> void:
	var b: Dictionary = m["blocks"]
	b["ending"] = true
	hat(m, "end")
	code(m, "end", [why if why != "" else "completion"])
	b["ending"] = false
	for s in b["shows"].keys():
		if b["shows"][s]["run"]:
			b["shows"].erase(s)
	give(m, -1, "", true)
	b["lines"].clear()
	b["award_until"] = 0.0
	b["prog"] = null
	b["panel_on"] = true
	game_shows_off(m)               # PAD-2369
	let_go(m)


func any_shot(m: Dictionary, name: String = "") -> void:
	if m["running"]:
		hat(m, "anyshot")
	if m["running"]:
		code(m, "scored", [name])


static func _when(wh: int, ran: bool) -> bool:
	return wh == WHEN_ANY or (wh == WHEN_RUNNING and ran) or (wh == WHEN_IDLE and not ran)


# A switch made while a ball is in play; ran: {mode file: it ran before the switch}.
func switch(name: String, ran: Dictionary) -> void:
	var now: float = host.b_now()
	for m in modes:
		var b: Dictionary = m["blocks"]
		var was: bool = ran.get(m["file"], false)
		if m.get("code_run") != null:      # PAD-2495: its hits while it runs were shot()'s
			if not was and not m["running"]:
				code(m, "idle", [name])
			continue
		var sw: int = b["names"]["bsw"].find(name)
		if was and sw >= 0:
			b["hits"][sw] = b["hits"].get(sw, 0) + 1
		for sc in b["scripts"]:
			var hh: Array = sc[0]
			if hh[0] == "shot" and hh[1] == sw and sw >= 0 and _when(hh[2], was):
				run(m, sc[1])
			elif hh[0] == "switch" and _when(hh[1], was):
				run(m, sc[1])
			elif hh[0] == "dhit" and _when(hh[1], was) and sw in hh[2] and not drop_knocking(name):
				run(m, sc[1])           # PAD-2789
			elif hh[0] == "combo" and _when(hh[3], was) and sw >= 0:
				var c: int = hh[1]
				var steps: Array = hh[4]
				if steps.is_empty():
					continue
				var p: int = b["cstep"][c]
				if p < steps.size() and sw in steps[p]:
					p += 1
				elif sw in steps[0]:
					p = 1
				else:
					continue
				b["cat"][c] = now
				if p >= steps.size():
					b["cstep"][c] = 0
					b["chain"] += 1
					host.b_log("%s: combo %d made (chain %d)" % [m["name"], c + 1, b["chain"]])
					run(m, sc[1])
				else:
					b["cstep"][c] = p
		if b["lit"] != null and not m["running"] and sw == b["lit"][0] and host.b_playing() and host.b_can_start(m):
			host.b_log("%s: its lit switch %s: start" % [m["name"], name])
			host.b_start(m, "its lit switch")


# ============================================================================ PAD-2133: saved progress
# tools/jjp_emu/padsaved.h in GDScript (the same file, the same rules; padblocks_proc.py's SavedStore is its Python
# twin). A blocks variable whose reset is "saved" (each player's) or "saved_all" (everyone's) is kept over games and
# power cycles in user://pad_saved.progress beside pad_settings.cfg. One line a value, "<owner> <key> <value>"; owner
# m (everyone's) or p1..p4 (that player slot's). Kept whole in memory and written whole (.new, then renamed) 2 s after
# the first change. A changed value moves to the end; when the file would pass 16 KB the lines at the front, the
# values longest unchanged, make room.
class SavedStore:
	const MAX := 16384
	const KEY_MAX := 48
	const FLUSH := 2.0
	var path := ""
	var lines: Array = []
	var dirty_at := -1.0
	var gen := 1
	var log_fn: Callable

	func _init(lf: Callable) -> void:
		log_fn = lf

	func _log(msg: String) -> void:
		if log_fn.is_valid():
			log_fn.call(msg)

	func _now() -> float:
		return Time.get_ticks_msec() / 1000.0

	func stamp() -> int:
		return gen

	static func key_ok(k: String) -> bool:
		if k.is_empty() or k.length() >= KEY_MAX:
			return false
		for c in k:
			if not ((c >= "a" and c <= "z") or (c >= "A" and c <= "Z") or (c >= "0" and c <= "9") or c in "_.:-"):
				return false
		return true

	static func owner_of(p: int) -> String:
		return "m" if p <= 0 else "p%d" % mini(p, 99)

	func _size() -> int:
		var n := 0
		for x in lines:
			n += x.length() + 1
		return n

	func _shown() -> String:
		return ProjectSettings.globalize_path(path)

	# The store's file, read once: how many values it holds (-1: none yet).
	func load_file(p: String) -> int:
		path = p
		lines = []
		dirty_at = -1.0
		var f := FileAccess.open(p, FileAccess.READ)
		if f == null:
			_log("saved progress: nothing saved yet (%s)" % _shown())
			return -1
		var text := f.get_buffer(MAX).get_string_from_ascii()
		f.close()
		if not text.is_empty() and not text.ends_with("\n"):     # a torn last line: dropped
			text = text.substr(0, text.rfind("\n") + 1)
		var n := text.count("\n")
		var parts := text.split("\n")
		for i in range(n):
			if not parts[i].is_empty():
				lines.append(parts[i])
		_log("saved progress: %d values read from %s" % [n, _shown()])
		return n

	func _find(head: String) -> int:
		for i in range(lines.size()):
			var ln: String = lines[i]
			if not ln.begins_with(head) or ln.length() <= head.length():
				continue
			var w := ln.substr(head.length())
			var d := w.substr(1) if w.begins_with("-") else w
			if " " in w or d.is_empty() or not d.is_valid_int() or d.begins_with("+") or d.begins_with("-"):
				continue
			return i
		return -1

	# Player p's (0: everyone's) value of key, or dflt.
	func get_value(key: String, p: int, dflt: int) -> int:
		if path.is_empty() or not key_ok(key):
			return dflt
		var head := "%s %s " % [owner_of(p), key]
		var i := _find(head)
		return dflt if i < 0 else lines[i].substr(head.length()).to_int()

	# Player p's (0: everyone's) key is v from now: written 2 s after the first change.
	func put(key: String, p: int, v: int) -> void:
		if path.is_empty() or not key_ok(key):
			return
		var head := "%s %s " % [owner_of(p), key]
		var i := _find(head)
		if i >= 0 and lines[i].substr(head.length()).to_int() == v:
			return
		var line := "%s%d" % [head, v]
		var kept: Array = []
		for x in lines:
			if not x.begins_with(head):
				kept.append(x)
		lines = kept
		while not lines.is_empty() and _size() + line.length() + 1 > MAX:
			lines.pop_front()
		lines.append(line)
		if dirty_at < 0.0:
			dirty_at = _now()

	func write(why: String) -> void:
		dirty_at = -1.0
		if path.is_empty():
			return
		var tmp := path + ".new"
		var f := FileAccess.open(tmp, FileAccess.WRITE)
		if f == null:
			_log("saved progress: FAIL - %s cannot be written (%s); the changes are lost at power-off" % [
				_shown(), error_string(FileAccess.get_open_error())])
			return
		var text := ""
		for x in lines:
			text += x + "\n"
		f.store_string(text)
		f.flush()
		f.close()
		var err := DirAccess.rename_absolute(tmp, path)
		if err != OK:
			_log("saved progress: FAIL - %s cannot be written (%s); the changes are lost at power-off" % [
				_shown(), error_string(err)])
			return
		_log("saved progress: written (%d values, %s)" % [lines.size(), why])

	# Every value gone (the Saved Progress row read Clear), written at once.
	func clear(why: String) -> void:
		lines = []
		gen += 1
		write(why)

	func tick() -> void:
		if dirty_at >= 0.0 and _now() - dirty_at >= FLUSH:
			write("changed")


static func saved_store(log_fn: Callable):
	return SavedStore.new(log_fn)


func _up() -> int:
	return host.b_player_up() if host.has_method("b_player_up") else host.b_player()


# pbblocks.h pb_saved: what each mode's saved variables became is put in the store (a "saved" one as the player's it
# was read for, a "saved_all" one as everyone's), then, for another player p (0: none up) or after a Clear, they are
# read again.
func saved(p: int) -> void:
	var st = store
	if st == null:
		return
	for m in modes:
		var b: Dictionary = m["blocks"]
		if b["skey"].is_empty():
			continue
		var vr: Array = b["var"]
		if b["sv_p"] != -9 and b["sv_stamp"] == st.stamp():
			for i in b["skey"]:
				if i >= vr.size() or vr[i] == b["sv_last"].get(i, 0):
					continue
				if b["reset"][i] == R_SAVED and b["sv_p"] <= 0:
					continue
				st.put(b["skey"][i], 0 if b["reset"][i] == R_SAVED_ALL else b["sv_p"], vr[i])
				b["sv_last"][i] = vr[i]
		if p != b["sv_p"] or b["sv_stamp"] != st.stamp():
			for i in b["skey"]:
				if i >= vr.size():
					continue
				if b["reset"][i] == R_SAVED_ALL:
					vr[i] = st.get_value(b["skey"][i], 0, start_of(b, i))
				elif b["reset"][i] == R_SAVED:
					vr[i] = st.get_value(b["skey"][i], p, start_of(b, i)) if p > 0 else start_of(b, i)
				b["sv_last"][i] = vr[i]
				b["last"][i] = vr[i]         # PAD-2369: read, not changed
			if p > 0 and p != b["sv_p"]:
				host.b_log("modes: %s: saved progress of player %d read" % [m["name"], p])
			b["sv_p"] = p
			b["sv_stamp"] = st.stamp()
	st.tick()


# The game is over: the last player's saved values are put in the store, then none are read.
func game_end() -> void:
	if store == null:
		return
	saved(_up())
	for m in modes:
		m["blocks"]["sv_p"] = -9
	saved(0)


func ball_end() -> void:
	if ball_done:
		return
	ball_done = true
	ball_no += 1
	save_over("the ball ended")      # PAD-2743
	saved(_up())                 # PAD-2133: what the ball's player saved, before and after its hats
	for m in modes:
		var b: Dictionary = m["blocks"]
		b["cstep"].fill(0)
		b["chain"] = 0
		hat(m, "ballend")
		code(m, "ball", ["end"])
		let_go(m)                    # PAD-2369
	saved(_up())


# A ball starts. The game's modes count from the game's start (none running), so one the game starts with the
# ball, a moment before this, still counts as started.
func ball_start() -> void:
	ball_done = false
	last_balls = -1
	if gm_running == null:
		for m in modes:
			if not m["blocks"]["names"]["bgm"].is_empty() or m.get("code_run") != null:
				gm_running = {}
				break
	saved(_up())                 # PAD-2133: the ball's player's saved values
	for m in coded:
		code(m, "ball", ["start"])


# ---- PAD-2743: a mode's ball save with its light, its grace, its limit and its stop.  The game's own ball save does the
# saving: its timer is kept at what ours has left, light and grace together, and a longer one of the game's own goes on
# when ours is over.  The light is ours for as long as it runs: lit, blinking at the end, dark in the grace.
var sv = null      # {m, lamps, flash, grace, most, n, end, game_end, state}


# whether one is on, as the light says: the grace is not told
func save_lit() -> bool:
	return sv != null and host.b_now() < sv["end"]


func save_start(m: Dictionary, s: Array) -> void:
	var now: float = host.b_now()
	if s[5] != 0 and save_lit():
		host.b_log("%s: ball save: one is running with %.1f s left, kept as it is" % [m["name"], sv["end"] - now])
		return
	var left: float = host.b_save_left()
	if left < 0.0 or s[1] < 1 or not host.b_in_game():
		host.b_log("%s: ball save refused: %s" % [m["name"], "no ball is in play" if left >= 0.0 else "this game has no ball save to ask"])
		return
	var game_end := now + left                   # the game's own, which ours never cuts short
	if sv != null:
		save_light(-1)
		game_end = sv["game_end"]
	var lamps := []
	for l in s[7]:
		var n = name_of(m["blocks"], "blamp", l)
		if n != null:
			lamps.append(n)
	sv = {"m": m, "lamps": lamps, "flash": s[2] / 1000.0, "grace": s[3] / 1000.0, "most": s[6], "hand": s[4] != 0, "n": 0,
		"end": now + s[1], "game_end": game_end, "state": -1}
	save_ask(now)
	host.b_log("%s: ball save %d s, flashing its last %d ms, grace %d ms, light %s, %s" % [m["name"], s[1], s[2], s[3],
		"none" if lamps.is_empty() else ", ".join(lamps), ("at most %d saved" % s[6]) if s[6] > 0 else "no limit"] + (", launched by the player" if s[4] != 0 else ""))
	save_tick(now)


# the game's saver to what is left of ours
func save_ask(now: float) -> void:
	var want: float = maxf(sv["end"] + sv["grace"], sv["game_end"]) - now
	if absf(host.b_save_left() - want) > 0.05:
		host.b_save_set(want)


func save_stop(m: Dictionary) -> void:
	if sv == null:
		return
	var now: float = host.b_now()
	if sv["end"] > now + sv["flash"]:
		sv["end"] = now + sv["flash"]
		save_ask(now)
	host.b_log("%s: ball save stopped: %d ms of its light left, then %d ms of grace" % [m["name"],
		roundi(maxf(0.0, sv["end"] - now) * 1000), roundi(sv["grace"] * 1000)])
	save_tick(now)


func save_light(rgb: int) -> void:
	for n in sv["lamps"]:
		host.b_paint(n, rgb)


func save_tick(now: float) -> void:
	if sv == null:
		return
	var left: float = sv["end"] - now
	if left + sv["grace"] <= 0.0:
		save_over("its time is up")
		return
	if left > 0.0 and host.b_save_left() < left - 1.0:
		save_ask(now)
	var state: int = 0 if left <= 0.0 else 1 if left > sv["flash"] else 2 + int(now * 8.0) % 2
	if state != sv["state"]:
		var was: int = sv["state"]
		sv["state"] = state
		if mini(state, 2) != mini(was, 2):
			host.b_log("ball save: the light %s" % ["is out", "is on", "blinks"][mini(state, 2)])
		save_light(0xffffff if state in [1, 3] else 0)


# the game gives a drained ball back, whoever's ball save it is
func ball_saved() -> void:
	for m in modes:
		for sc in m["blocks"]["scripts"]:
			if sc[0][0] == "saved" and _when(sc[0][1], bool(m["running"])):
				run(m, sc[1])
	if sv == null:
		return
	sv["n"] += 1
	host.b_log("ball save of %s: ball %d saved" % [sv["m"]["name"], sv["n"]])
	if sv["hand"]:
		host.b_save_hand()
	if sv["most"] > 0 and sv["n"] >= sv["most"]:
		save_over("its limit is reached")
	else:
		save_ask(host.b_now())       # a game whose save ends with the ball it gave back


func save_over(why: String) -> void:
	if sv == null:
		return
	save_light(-1)
	var was: Dictionary = sv
	sv = null
	if why != "the ball ended" and host.b_save_left() > 0.0:
		host.b_save_set(maxf(0.0, was["game_end"] - host.b_now()))
	host.b_log("ball save of %s over (%s): %d saved" % [was["m"]["name"], why, was["n"]])


func game_start() -> void:
	save_over("a new game")
	played.clear()
	gm_running = null
	ball_done = false
	for m in modes:
		var b: Dictionary = m["blocks"]
		for k in b["painted"].keys():
			host.b_paint(name_of(b, "blamp", k), -1)
		game_shows_off(m)            # PAD-2369
		let_go(m)
		clear_game(b)
	saved(_up())                 # PAD-2133: everyone's saved values, and player 1's
	for m in coded:
		code(m, "ball", ["game"])


# PAD-2691: drop targets stood up, or knocked down.  One entry a coil, fired a third of a second apart so two never pull
# at once; a coil at most once a second.  One already where it was asked to be is left alone, and one that did not get
# there is tried again, three times in all.  Only with a ball in play and no tilt.
var drop_said := false      # PAD-2748: a switch not known yet was logged
var drops := []             # [{m, up, coil, down_is, sw, tries, due}]
var drop_last := {}         # coil -> when it last fired
var drop_gap := 0.0


func drop_ask(m: Dictionary, up: bool, coil: String, down_is: bool, sw: Array) -> void:
	var left := []
	for d in drops:         # the newest word on a target is the one that counts
		var same: bool = d["coil"] == coil
		for k in sw:
			if k in d["sw"]:
				same = true
		if not same:
			left.append(d)
	left.append({"m": m, "up": up, "coil": coil, "down_is": down_is, "sw": sw, "tries": 0, "due": 0.0})
	drops = left


# PAD-2789: a mode's own coil is knocking this target down: its switch is no ball's hit
func drop_knocking(name: String) -> bool:
	for d in drops:
		if not d["up"] and d["tries"] > 0 and name in d["sw"]:
			return true
	return false


# PAD-2748: 0 every one of these targets is up, 2 every one is down, 1 some are; -1 not known (said once)
func drop_state(m: Dictionary, of: Array) -> int:
	var down := 0
	for t in of:
		var n = name_of(m["blocks"], "bsw", t[0])
		var on: int = host.b_switch_on(str(n)) if n != null else -1
		if on < 0:
			if not drop_said:
				drop_said = true
				host.b_log("%s: a drop target's switch is not known yet: it is neither up nor down" % m["name"])
			return -1
		if (on == 1) == (int(t[1]) == 1):
			down += 1
	return -1 if of.is_empty() else 2 if down == of.size() else 1 if down > 0 else 0


# 1 its targets are where they were asked to be, 0 not, -1 nothing can tell
func drop_there(d: Dictionary) -> int:
	if d["sw"].is_empty():
		return -1
	var got := 1
	for n in d["sw"]:
		var on: int = host.b_switch_on(str(n)) if n != null else -1
		if on < 0:
			return -1
		if ((on == 1) == d["down_is"]) == d["up"]:
			got = 0
	return got


func drop_tick(now: float) -> void:
	if drops.is_empty():
		return
	var live: bool = host.b_playing()
	var left := []
	for d in drops:
		var who := "%s: drop targets, coil %s: " % [d["m"]["name"], d["coil"]]
		var way := "up" if d["up"] else "down"
		if not live:
			host.b_log(who + "left alone (no ball in play)")
			continue
		if now < d["due"] or now < drop_gap:
			left.append(d)
			continue
		var there := drop_there(d)
		if there == 1 or (there < 0 and d["tries"] > 0):
			host.b_log(who + ("asked " if there < 0 else "" if d["tries"] > 0 else "already ") + way)
			continue
		if d["tries"] >= 3:
			host.b_log(who + "not %s after 3 tries" % way)
			continue
		left.append(d)
		if now - drop_last.get(d["coil"], -9.0) < 1.0:
			continue
		d["tries"] += 1
		d["due"] = now + 1.0
		drop_gap = now + 0.3
		drop_last[d["coil"]] = now
		host.b_coil(d["m"], d["coil"], 0)
	drops = left


func tick() -> void:
	var now: float = host.b_now()
	if now - painted_at < 0.02:
		return
	painted_at = now
	var h = host
	var in_game: bool = h.b_in_game()
	var balls: int = h.b_balls()
	if in_game and balls >= 0 and balls < last_balls:
		for m in modes:
			hat(m, "drain")
			code(m, "ball", ["drain"])
	last_balls = balls
	drop_tick(now)              # PAD-2691
	if in_game and now - polled >= 0.1:
		polled = now
		poll_game_modes()
	save_tick(now)               # PAD-2743
	if not coded.is_empty():
		code_tick(now, in_game)
	if not place_after.is_empty():
		place_tick(in_game)
	if store != null:            # PAD-2133: a change put in the store; another player up
		saved(_up())
	for m in modes:
		var b: Dictionary = m["blocks"]
		for k in range(b["t_end"].size()):
			var end: float = b["t_end"][k]
			if end != 0.0 and now >= end:
				b["t_end"][k] = 0.0
				h.b_log("%s: timer %d ran out" % [m["name"], k + 1])
				for sc in b["scripts"]:
					if sc[0][0] == "timer" and sc[0][1] == k:
						run(m, sc[1])
		for sc in b["scripts"]:
			var hh: Array = sc[0]
			if hh[0] == "combo" and b["cstep"][hh[1]] != 0 and (now - b["cat"][hh[1]]) * 1000.0 > hh[2]:
				b["cstep"][hh[1]] = 0
				b["chain"] = 0
		if m["running"]:
			var i := -1
			for sc in b["scripts"]:
				i += 1
				if not m["running"]:
					break
				var hh: Array = sc[0]
				if hh[0] == "every" and hh[1] > 0 and now >= b["every_next"].get(i, now):
					var nxt: float = b["every_next"].get(i, now) + hh[1] / 1000.0
					b["every_next"][i] = nxt if nxt >= now else now + hh[1] / 1000.0
					run(m, sc[1])
				elif hh[0] == "left" and m["seconds"] > 0 and not b["left_done"].has(i) and m["left"] <= hh[1]:
					b["left_done"][i] = true
					run(m, sc[1])
		if b["award_until"] != 0.0 and now >= b["award_until"]:
			b["award_until"] = 0.0
			b["lines"].erase(LINE_AWARD)
			b["lines"].erase(LINE_AWARD_SUB)
			h.b_redraw()
		if b["lit"] != null and not m["running"] and in_game and not b["held"].has(b["lit"][1]):
			take(m, b["lit"][1], OWN_LIT, b["lit"][2], b["lit"][3], 0)
		paint_shows(m, now)
		for k in b["held"].keys():
			if b["held"].has(k):
				paint_one(m, k, b["held"][k], now)
	menu_tick(now)                   # PAD-2369
	var up := _up() > 0
	for m in modes:
		game_shows_tick(m, now)
		var_changes(m, up)
	if not watched.is_empty():
		live_look()
	for m in watched:
		watch_tick(m)


# ------------------------------------------------------------ PAD-2392: Try it's watched build
# A watched mode says which of its blocks run, and its values, in the file blk_<key> of the folder PAD_BLK_DIR
# (spike2_emu/modes/sdk/blk_watch.h has its layout), and stops at a block when the helper (blkwatch_core.py) asks.
# Only the emulator sets PAD_BLK_DIR, and only Try it's build has the ids: a machine's modes do none of this.
func _watch_ready() -> void:
	var folder := OS.get_environment("PAD_BLK_DIR")
	if folder == "":
		return
	for m in modes:
		var w = m["blocks"].get("watch")
		if w == null:
			continue
		w["path"] = folder.path_join("blk_" + w["key"])
		if not _watch_new(m, 0):      # made anew: another run's is of no use
			host.b_log("%s: its blocks cannot be watched: %s cannot be written" % [m["name"], w["path"]])
			continue
		watched.append(m)


func _watch_new(m: Dictionary, frozen: int) -> bool:
	var f := FileAccess.open(m["blocks"]["watch"]["path"], FileAccess.WRITE)
	if f == null:
		return false
	var d := _watch_data(m)
	d.encode_u32(56, frozen)
	f.store_buffer(d)
	f.close()
	return true


# ------------------------------------------------------------ PAD-2746: a changed mode, while the game runs
# In a run Try it watches, blkwatch_core.py puts a mode's changed program in the watch files' folder as
# live_<key>.swap: a number on the first line, then the .blk's lines. It is taken when the mode is not running, and
# live_<key>.done says what became of it: "<number> ok", "<number> wait" (after its run) or "<number> no <why>".
var live_at := 0
var live_had := {}          # key -> the last number answered for good
var live_said := {}         # key -> what .done says


func live_look() -> void:
	var t := Time.get_ticks_msec()
	if t - live_at < 400:
		return
	live_at = t
	for m in watched:
		var w: Dictionary = m["blocks"]["watch"]
		var at: String = w["path"].get_base_dir().path_join("live_" + w["key"])
		var f := FileAccess.open(at + ".swap", FileAccess.READ)
		if f == null:
			continue
		var n := f.get_line().strip_edges()
		if n == "" or live_had.get(w["key"], "") == n:
			continue
		var said := n + " wait"
		if not m["running"]:
			var why := live_take(m, f.get_buffer(f.get_length() - f.get_position()).get_string_from_utf8())
			said = n + (" ok" if why == "" else " no " + why)
			live_had[w["key"]] = n
			host.b_log("%s: %s" % [m["name"], "its changed rules are in" if why == "" else "its changed rules not taken: " + why])
		if live_said.get(w["key"], "") == said:
			continue
		live_said[w["key"]] = said
		var out := FileAccess.open(at + ".done", FileAccess.WRITE)
		if out != null:
			out.store_string(said + "\n")
			out.close()


# The mode's program for *text*'s -> "", or why it keeps the one it has. Its variables start again; saved ones stay.
func live_take(m: Dictionary, text: String) -> String:
	var b: Dictionary = parse(text, m["name"])
	if b["err"] != "":
		return "its blocks cannot be read: " + b["err"]
	var old: Dictionary = m["blocks"]
	if b.get("watch") == null or b["watch"]["key"] != old["watch"]["key"]:
		return "it is another mode's"
	if not b["skey"].is_empty() and store == null:
		return "it saves a variable between games now"
	if not claims() and b["scripts"].any(func(sc): return sc[0][0] == "place"):
		return "it takes the place of one of the game's own modes now"
	saved(_up())
	game_shows_off(m)
	let_go(m)
	for k in old["painted"].keys():
		host.b_paint(name_of(old, "blamp", k), -1)
	var frozen := maxi(0, _watch_word(m, 56))
	b["watch"]["path"] = old["watch"]["path"]
	m["blocks"] = b
	_watch_new(m, frozen)
	saved(_up())
	host.b_redraw()
	return ""


# The time the game stood still while it was paused, in ms: the helper keeps it in the file
func frozen_ms() -> int:
	if watched.is_empty():
		return 0
	return maxi(0, _watch_word(watched[0], 56))


static func _watch_word(m: Dictionary, at: int) -> int:
	var f := FileAccess.open(m["blocks"]["watch"]["path"], FileAccess.READ)
	if f == null:
		return -1
	f.seek(at)
	return f.get_32()


func _watch_data(m: Dictionary) -> PackedByteArray:
	var b: Dictionary = m["blocks"]
	var w: Dictionary = b["watch"]
	var now: float = host.b_now()
	var nt: int = b["t_end"].size()
	var at: int = 64 + 4 * w["n"]
	var end: int = (at + 4 * nt + 7) & ~7
	var d := PackedByteArray()
	d.resize(end + 8 * b["var"].size())
	d.encode_u32(0, 0x424C4B57)
	d.encode_u32(4, 1)
	d.encode_u32(8, w["n"])
	d.encode_u32(12, b["var"].size())
	d.encode_u32(16, nt)
	d.encode_u32(20, 1 if m["running"] else 0)
	d.encode_u32(24, ceili(maxf(0.0, m["left"])) if m["running"] and m["seconds"] > 0 else 0xFFFFFFFF)
	d.encode_u32(28, maxi(0, host.b_player()))
	d.encode_u32(32, w["seq"])
	d.encode_u32(36, w["last"])
	d.encode_u32(40, int(now * 1000.0) & 0xFFFFFFFF)
	for i in range(w["n"]):
		d.encode_u32(64 + 4 * i, w["hits"][i])
	for i in range(nt):
		var t: float = b["t_end"][i]
		d.encode_s32(at + 4 * i, maxi(0, int((t - now) * 1000.0)) if t != 0.0 else -1)
	for i in range(b["var"].size()):
		d.encode_s64(end + 8 * i, int(b["var"][i]))
	return d


# All but the four words the helper writes (bytes 48 to 63)
func _watch_write(m: Dictionary, d: PackedByteArray) -> void:
	var w: Dictionary = m["blocks"]["watch"]
	var f := FileAccess.open(w["path"], FileAccess.READ_WRITE)
	if f == null:
		return
	w["seq"] += 1
	d.encode_u32(32, w["seq"])
	f.seek(64)
	f.store_buffer(d.slice(64))
	f.seek(0)
	f.store_buffer(d.slice(0, 48))
	f.close()
	w["said"] = 0


# Before each block (and first in each script): it runs now
func watch_at(m: Dictionary, id: int) -> void:
	var w = m["blocks"].get("watch")
	if w == null or w["path"] == "" or id < 0 or id >= w["n"]:
		return
	w["hits"][id] += 1
	w["last"] = id
	w["said"] = 1000                        # written at the end of this tick
	if _watch_word(m, 48) != 1:
		return
	_watch_write(m, _watch_data(m))
	var ctl := PackedByteArray()
	ctl.resize(8)
	ctl.encode_u32(4, id + 1)
	_watch_ctl(w, 48, ctl)
	var t0 := Time.get_ticks_msec()         # the helper freezes the game here; alone it goes on after 2 s
	while Time.get_ticks_msec() - t0 < 2000:
		if _watch_word(m, 52) <= 0:
			return
		OS.delay_msec(2)
	_watch_ctl(w, 52, ctl.slice(0, 4))


static func _watch_ctl(w: Dictionary, at: int, d: PackedByteArray) -> void:
	var f := FileAccess.open(w["path"], FileAccess.READ_WRITE)
	if f != null:
		f.seek(at)
		f.store_buffer(d)
		f.close()


# The end of each tick: what changed, and a few times a second that it is alive
func watch_tick(m: Dictionary) -> void:
	var w: Dictionary = m["blocks"]["watch"]
	var d := _watch_data(m)
	var sum := hash([d.slice(20, 32), d.slice(64)])
	w["said"] += 1
	if sum == w["sum"] and w["said"] < 15:
		return
	w["sum"] = sum
	_watch_write(m, d)


func poll_game_modes() -> void:
	var names := {}
	for m in modes:
		for n in m["blocks"]["names"]["bgm"]:
			names[n] = true
	if names.is_empty() and coded.is_empty():
		return
	var on := {}
	for n in host.b_game_modes():
		if names.has(n) or not coded.is_empty():      # PAD-2495: code hears of every one of the game's modes
			on[n] = true
	if gm_running != null:
		var up: int = host.b_player()
		var ups := []
		for n in on.keys():
			if not gm_running.has(n):
				ups.append(n)
		ups.sort()
		for n in ups:
			played["%d|%s" % [up, n]] = true
			host.b_log("the game's %s started" % n)
			played_hat(n, 0)
		var downs := []
		for n in gm_running.keys():
			if not on.has(n):
				downs.append(n)
		downs.sort()
		for n in downs:
			host.b_log("the game's %s ended" % n)
			played_hat(n, 1)
	gm_running = on


func played_hat(name: String, which: int) -> void:
	for m in modes:
		var b: Dictionary = m["blocks"]
		for sc in b["scripts"]:
			if sc[0][0] == "played" and name_of(b, "bgm", sc[0][1]) == name and sc[0][2] == which:
				run(m, sc[1])
		code(m, "game_mode", [name, which == 0])


# ------------------------------------------------------------ the screen
# What the panel shows of a mode's blocks
static func panel_on(m: Dictionary) -> bool:
	var b = m.get("blocks")
	return b == null or b["panel_on"]


# the number in place of its total, or null
static func prog(m: Dictionary):
	var b = m.get("blocks")
	return null if b == null else b["prog"]


# its text lines in order: [[text, rgb], ...]
static func screen_lines(m: Dictionary) -> Array:
	var b = m.get("blocks")
	if b == null:
		return []
	var ks: Array = b["lines"].keys()
	ks.sort()
	var out := []
	for k in ks:
		out.append(b["lines"][k])
	return out

# ------------------------------------------------------------ in the place of the game's modes (PAD-2042)
func _mine(sc: Array, b: Dictionary, name: String) -> bool:
	if sc[0][0] != "place":
		return false
	var n = name_of(b, "bgm", sc[0][1])
	return n != null and str(n).to_lower() == name.to_lower()


# Whether any mode has a When the game starts one of its modes script (for this game mode, if given).
func claims(name: String = "") -> bool:
	for m in modes:
		for sc in m["blocks"]["scripts"]:
			if sc[0][0] == "place" and (name == "" or _mine(sc, m["blocks"], name)):
				return true
		if m.get("code_run") != null and (code_place(m, name) if name != "" else not m["code_run"].place_of.is_empty()):
			return true
	return false


# The game is starting its mode name; the scripts that take its place run first.  True: the game's start is
# held off (go starts it later, if a script let it run).
func place(name: String, go: Callable) -> bool:
	var mine := []
	for m in modes:
		for sc in m["blocks"]["scripts"]:
			if _mine(sc, m["blocks"], name):
				mine.append([m, sc[1]])
		if not m["running"] and code_place(m, name):      # PAD-2495
			mine.append([m, null])
	if mine.is_empty() or not host.b_in_game() or placing:
		return false
	var key := name.to_lower()
	if place_by.has(key):        # the game starts it again while ours runs in its place (or waits to): held off
		var now = place_by[key]
		var waits := false
		for a in place_after:
			if is_same(a["m"], now):
				waits = true
		if now["running"] or waits:
			host.b_log("the game's %s: held off again, %s runs in its place" % [name, now["name"]])
			return true
	var before := {}
	for m in modes:
		if m["running"]:
			before[m["name"]] = true
	placing = true
	place_pass = false
	for it in mine:
		if it[1] == null:
			code(it[0], "place", [name])
		else:
			run(it[0], it[1])
	var passed := place_pass
	placing = false
	place_pass = false
	var started := []
	for m in modes:
		if m["running"] and not before.has(m["name"]):
			started.append(m)
	if not started.is_empty():
		place_by[key] = started[0]
	if passed and not started.is_empty():
		host.b_log("the game's %s starts when %s ends (let run)" % [name, started[0]["name"]])
		place_after.append({"name": name, "go": go, "m": started[0], "ball": ball_no})
		return true
	if passed:
		host.b_log("the game's %s: let run now" % name)
		return false
	if not started.is_empty():
		host.b_log("the game's %s: not started, %s runs in its place" % [name, started[0]["name"]])
	else:
		host.b_log("the game's %s: not started (its place script started nothing and did not let it run)" % name)
	return true


func place_tick(in_game: bool) -> void:
	var keep := []
	for a in place_after:
		if a["m"]["running"]:
			keep.append(a)
		elif not in_game or a["ball"] != ball_no:
			host.b_log("the game's %s: not started after %s - the ball ended first" % [a["name"], a["m"]["name"]])
		else:
			host.b_log("the game's %s starts after %s (let run)" % [a["name"], a["m"]["name"]])
			a["go"].call()
	place_after = keep
