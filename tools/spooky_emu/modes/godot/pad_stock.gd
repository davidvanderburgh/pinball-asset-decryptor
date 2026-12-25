extends RefCounted
# pad_stock.gd - PAD-2368: the .stock files, which change the game's own modes.
#
#   mode = <its key in Modes.all_modes>
#   points = 5000        every award of the mode gives this
#   points_x = 2         every award of the mode is multiplied (points wins over it)
#   shots_off = left_ramp    the mode no longer hears these switches; the game's other modes do
#
# Each mode named gets a script of ours that extends its own: a function that scores is wrapped, so an award
# made inside it is known to be this mode's, and a shots_off switch's handler does nothing and lets the switch go on.
# Game's score() is extended the same way and asks award() for the points.  stock.json (made by mkspkmodes.py
# from the port) has the declarations of the functions to wrap.
# The functions wrapped hold no await, so what is on the stack is what is running.

var pad = null                # pad_modes.gd: plog, parse, to_int
var by := {}                  # mode key -> {"file", "points", "points_x"}
var stack: Array[String] = []


static func files(dir: String) -> Array:
	var out := []
	for fn in DirAccess.get_files_at(dir):
		if fn.ends_with(".stock"):
			out.append(fn)
	out.sort()
	return out


func load_files(p, here: String, dir: String, modes, game) -> void:
	pad = p
	var wraps = JSON.parse_string(FileAccess.get_file_as_string(here.path_join("stock.json")))
	if not wraps is Dictionary:
		pad.plog("STOCK: FAIL - no stock.json beside the runtime: the game's modes are as they were")
		return
	var scores := false
	for fn in files(dir):
		var cfg: Dictionary = pad.parse(FileAccess.get_file_as_string(dir.path_join(fn)))
		var key := str(cfg.get("mode", "")).strip_edges()
		if not modes.all_modes.has(key) or not wraps.has(key):
			pad.plog("STOCK %s: FAIL - the game has no mode %s" % [fn, key])
			continue
		if by.has(key):
			pad.plog("STOCK %s: FAIL - %s already changes %s" % [fn, by[key]["file"], key])
			continue
		var e := {"file": fn, "points": -1, "points_x": 1.0}
		if str(cfg.get("points", "")) != "":
			e["points"] = pad.to_int(cfg["points"])
		if str(cfg.get("points_x", "")) != "":
			e["points_x"] = float(str(cfg["points_x"]))
		var decls: Array = wraps[key] if e["points"] >= 0 or e["points_x"] != 1.0 else []
		var off: Array = Array(str(cfg.get("shots_off", "")).replace(",", " ").split(" ", false))
		if not _swap(modes.all_modes[key], _mode_src(modes.all_modes[key], key, decls, off)):
			pad.plog("STOCK %s: FAIL - %s cannot be changed" % [fn, key])
			continue
		by[key] = e
		scores = scores or not decls.is_empty()
		pad.plog("STOCK %s: %s%s%s" % [fn, key,
			"" if decls.is_empty() else (", every award gives %d" % e["points"]) if e["points"] >= 0
				else ", every award x%s" % e["points_x"],
			"" if off.is_empty() else ", no longer hears " + " ".join(PackedStringArray(off))])
	if scores and not _swap(game, _game_src(game)):
		pad.plog("STOCK: FAIL - the game's score cannot be changed: its modes score as they did")


# ------------------------------------------------------------ what the game's scripts call
func enter(key: String) -> void:
	stack.append(key)


func leave() -> void:
	stack.pop_back()


func award(n):
	if stack.is_empty() or not by.has(stack[-1]):
		return n
	var e: Dictionary = by[stack[-1]]
	if n <= 0:                # an award of nothing stays one
		return n
	var out: int = e["points"] if e["points"] >= 0 else roundi(n * e["points_x"])
	if out != n:
		pad.plog("STOCK %s: award %d (the game's %d)" % [stack[-1], out, n])
	return out


func goes_by(key: String, sw: String) -> bool:
	pad.plog("STOCK %s: %s goes by it" % [key, sw])
	return false


# ------------------------------------------------------------ the scripts
static func _args(decl: String) -> String:
	# "f(a: int, b = [1, 2]) -> int": "a, b"
	var s := decl.substr(decl.find("(") + 1)
	var out := PackedStringArray()
	var depth := 0
	var word := ""
	var quote := ""
	for c in s:
		if quote != "":
			if c == quote:
				quote = ""
		elif c == "\"" or c == "'":
			quote = c
		elif c in "([{":
			depth += 1
		elif c in ")]}":
			if depth == 0:
				break
			depth -= 1
		elif c == "," and depth == 0:
			out.append(word.split(":")[0].split("=")[0].strip_edges())
			word = ""
			continue
		word += c
	word = word.split(":")[0].split("=")[0].strip_edges()
	if word != "":
		out.append(word)
	return ", ".join(out)


func _mode_src(mode, key: String, decls: Array, off: Array) -> String:
	var path: String = mode.get_script().resource_path
	var src := "extends \"%s\"\n\nvar pad_stock = null\n\nfunc _init():\n\tpass\n" % path
	for d in decls:
		var decl := str(d)
		if decl.begins_with("sw_") and decl.substr(3, decl.find("_active(") - 3) in off:
			continue            # the switch's own handler scores: it goes altogether, below
		var call_it := "super.%s(%s)" % [decl.substr(0, decl.find("(")), _args(decl)]
		src += "\nfunc %s:\n\tpad_stock.enter(\"%s\")\n" % [decl, key]
		if decl.ends_with("-> void"):
			src += "\t%s\n\tpad_stock.leave()\n" % call_it
		else:
			src += "\tvar pad_was = %s\n\tpad_stock.leave()\n\treturn pad_was\n" % call_it
	for sw in off:
		src += "\nfunc sw_%s_active(_sw) -> bool:\n\treturn pad_stock.goes_by(\"%s\", \"%s\")\n" % [sw, key, sw]
	return src


func _game_src(game) -> String:
	return ("extends \"%s\"\n\nvar pad_stock = null\n\nfunc _init():\n\tpass\n\n" % game.get_script().resource_path +
		"func score(_points, _key = null) -> int:\n\treturn super.score(pad_stock.award(_points), _key)\n")


func _swap(obj, src: String) -> bool:
	if obj.get_script() == null or obj.get_script().resource_path == "":
		return false
	var s := GDScript.new()
	s.source_code = src
	if s.reload() != OK:
		return false
	var keep := {}
	for q in obj.get_property_list():
		if q["usage"] & PROPERTY_USAGE_SCRIPT_VARIABLE:
			keep[q["name"]] = obj.get(q["name"])
	obj.set_script(s)
	for n in keep:
		obj.set(n, keep[n])
	obj.set("pad_stock", self)
	return true
