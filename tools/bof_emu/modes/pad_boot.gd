extends Node
# PAD-2498: starts PAD's mode runtime on a real machine. This script, the runtime and the modes are inside the game
# program (mkbofmodes.pack_adds), and the pack's own override.cfg names it as an autoload.
#
# The runtime needs real files (its GDExtension cannot load from inside a pack, and its log goes beside it), so the
# pad/ folder is copied to user://pad when it is not there already, and the runtime is loaded from there. files.txt
# lists the files as "<size> <path>"; the stamp says which set was copied and is written last, so a copy the power
# cut short is made again at the next start. The sizes are checked at every start for the same reason.
#
# Whatever goes wrong here, the game itself starts as usual: one line in its log, and no modes.

const TO := "user://pad"
const STAMP := "stamp.txt"
const CHUNK := 4 << 20


func _ready() -> void:
	var why := _start()
	if why != "":
		print("PADBOOT: no custom modes: ", why)


func _start() -> String:
	var here: String = get_script().resource_path.get_base_dir()
	var stamp := FileAccess.get_file_as_string(here.path_join(STAMP))
	var files := {}
	for line in FileAccess.get_file_as_string(here.path_join("files.txt")).split("\n", false):
		var cut: int = line.find(" ")
		files[line.substr(cut + 1)] = int(line.substr(0, cut))
	if stamp == "" or files.is_empty():
		return "their list is missing from the game program"
	var to := ProjectSettings.globalize_path(TO)
	if not _there(to, stamp, files):
		var why := _copy(here, to, stamp, files)
		if why != "":
			return why
	var script = load(to.path_join("pad_modes.gd"))
	if script == null or not script.can_instantiate():
		return "the runtime did not load"
	var node: Node = script.new()
	node.name = "PadModesRuntime"
	add_child(node)
	return ""


func _there(to: String, stamp: String, files: Dictionary) -> bool:
	if not FileAccess.file_exists(to.path_join(STAMP)) or FileAccess.get_file_as_string(to.path_join(STAMP)) != stamp:
		return false
	for rel in files:
		var f := FileAccess.open(to.path_join(rel), FileAccess.READ)
		if f == null or f.get_length() != files[rel]:
			return false
	return true


func _copy(here: String, to: String, stamp: String, files: Dictionary) -> String:
	DirAccess.remove_absolute(to.path_join(STAMP))
	_clear(to.path_join("modes"))                    # a mode taken out of the update goes from the machine too
	for rel in files:
		var dst := to.path_join(rel)
		DirAccess.make_dir_recursive_absolute(dst.get_base_dir())
		var src := FileAccess.open(here.path_join(rel), FileAccess.READ)
		var out := FileAccess.open(dst, FileAccess.WRITE)
		if src == null or out == null:
			return "%s could not be copied to %s" % [rel, to]
		var left: int = files[rel]
		while left > 0:
			var part := src.get_buffer(mini(left, CHUNK))
			if part.is_empty():
				return "%s is cut short in the game program" % rel
			out.store_buffer(part)
			left -= part.size()
		out.flush()
		if out.get_length() != files[rel]:           # a full disk
			return "%s could not be written" % dst
		out.close()
	var f := FileAccess.open(to.path_join(STAMP), FileAccess.WRITE)
	if f == null:
		return "%s could not be written" % to
	f.store_string(stamp)
	f.close()
	print("PADBOOT: %d file(s) copied to %s" % [files.size(), to])
	return ""


func _clear(folder: String) -> void:
	var d := DirAccess.open(folder)
	if d == null:
		return
	for sub in d.get_directories():
		_clear(folder.path_join(sub))
	for name in d.get_files():
		d.remove(name)
	DirAccess.remove_absolute(folder)
