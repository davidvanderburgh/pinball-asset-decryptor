extends Node
# pad_playlog.gd - what a Godot game plays, for the app's Sound and video log (PAD-2754).
#
# One more autoload, named in the rig's override.cfg by playlog.sh's playlog_gd, only when the app asked for the log.
# It looks at the game's own players once a frame and writes a line for each one that started; it never touches them.
# What a line holds: pinball_decryptor/core/play_log.py.

const CAP := 8 << 20

var _out: FileAccess
var _wrote := 0
var _had := {}          # the player -> [playing, stream, position] a frame ago


func _ready() -> void:
	process_mode = Node.PROCESS_MODE_ALWAYS
	process_priority = 1 << 20
	_out = FileAccess.open(OS.get_environment("PAD_PLAYLOG_FILE"), FileAccess.READ_WRITE)
	if _out == null:
		set_process(false)
		return
	get_tree().node_added.connect(_seen)
	_walk(get_tree().root)
	print("pad_playlog: %d players, Godot %s" % [_had.size(), Engine.get_version_info().string])


func _walk(n: Node) -> void:
	_seen(n)
	for c in n.get_children(true):
		_walk(c)


func _seen(n: Node) -> void:
	if (n is AudioStreamPlayer or n is AudioStreamPlayer2D or n is AudioStreamPlayer3D or n is VideoStreamPlayer) \
			and not _had.has(n):
		_had[n] = [false, null, 0.0]
		n.tree_exiting.connect(_gone.bind(n))


func _gone(n: Node) -> void:
	_had.erase(n)


func _process(_dt: float) -> void:
	for n in _had:
		var was: Array = _had[n]
		var video: bool = n is VideoStreamPlayer
		var on: bool = n.is_playing()
		if not on:
			was[0] = false
			continue
		var stream = n.stream if video else _inside(n, n.stream)
		var at: float = n.stream_position if video else n.get_playback_position()
		var loops := _loops(n, stream, video)
		if not was[0] or not is_same(stream, was[1]) or (at < float(was[2]) - 0.01 and not loops):
			_note(n, stream, video, loops)
		was[0] = true
		was[1] = stream
		was[2] = at


# The song an interactive stream is at now (Winchester's music is one of those), else the stream itself. By name: an
# older engine has none of these classes.
func _inside(n: Node, stream):
	if stream == null or not stream.is_class("AudioStreamInteractive"):
		return stream
	var at = n.get_stream_playback()
	if at == null or not at.has_method("get_current_clip_index"):
		return stream
	var i: int = at.get_current_clip_index()
	var song = stream.get_clip_stream(i) if i >= 0 and i < stream.clip_count else null
	if song != null and song.is_class("AudioStreamSynchronized") and song.stream_count > 0:
		song = song.get_sync_stream(0)
	return song if song != null else stream


func _loops(n: Node, stream, video: bool) -> bool:
	if video:
		return "loop" in n and bool(n.get("loop"))
	if stream is AudioStreamWAV:
		return stream.loop_mode != AudioStreamWAV.LOOP_DISABLED
	return stream != null and "loop" in stream and bool(stream.get("loop"))


func _note(n: Node, stream, video: bool, loops: bool) -> void:
	if stream == null or _wrote > CAP:
		return
	var path: String = stream.resource_path
	if video and path.is_empty() and "file" in stream:
		path = str(stream.get("file"))
	if path.is_empty() and stream is AudioStreamRandomizer:       # the engine doesn't say which of them it took
		var of := []
		for i in stream.streams_count:
			var s = stream.get_stream(i)
			if s != null and not of.has(s.resource_path):
				of.append(s.resource_path)
		path = of[0] if of.size() == 1 else ""
	var ev := {"s": snappedf(Time.get_unix_time_from_system(), 0.001), "k": "video" if video else "sound"}
	if not video and ("music" in str(n.bus).to_lower() or "music" in str(n.name).to_lower()):
		ev["k"] = "music"
	ev["f"] = path if not path.is_empty() else str(n.name)
	if loops:
		ev["loop"] = 1
	var line := JSON.stringify(ev)
	_wrote += line.length() + 1
	_out.seek_end()
	_out.store_line(line)
	_out.flush()
