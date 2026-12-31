# pad_video.gd - a video mode played inside Looney Tunes (Godot 4.1), PAD-1675, epic PAD-1654.
#
# pad_modes.gd makes one of these when a mode with `video_mode = <slug>` starts. The engine and its drawing backend are
# padvm_gd.so (padgd.c: libpadvm as a GDExtension, class PadVM), loaded once through GDExtensionManager from
# padvm.gdextension beside this file. A play:
#   - the ball stays where it went in: this node runs before every other node each frame (process_priority) and takes
#     every coil-firing message out of the Warden's outbound queue before the Warden sends it (pulses 0x84 0x85 0x94
#     0x95 0xA6, holds 0x81 0xBA 0xBB 0xBF, set_pwm 0x83 with a power), keeping the last one per coil; at the end the
#     coil the game asked for most in the hold's first seconds (the holder's eject) is sent once
#   - the flippers off through Flippers.disable(), back with Flippers.enable() if they were on
#     Barrels of Fun has no such queue: its Coils' own calls are asked first (pad_modes.gd vm_hook_coils, PAD-2358),
#     and a coil left on or armed when the play ends gets that call then
#   - the engine steps 60 times a second of wall time (at most 4 a frame), the flipper buttons and the third button read
#     as held levels from Warden.switch_states; the library draws the newest list on a thread of its own and each
#     finished frame goes to an ImageTexture on a CanvasLayer over the game's screen (the stage fitted, centred)
#   - sounds as AudioStreamPlayers (the runtime's WAV reader), a clip through VideoStreamPlayer (Theora .ogv; no file:
#     its card stands 2 s); won or lost it pays through Game.score and the mode ends; every end from outside does the
#     same clean-up. Its last log line is vmrun's END line.
# Proofs: <slug>.replay / .inputs / .holds in the mode folder replay a recording, held at each listed step until
# <slug>.go names it.
extends Node

const IN_LEFT := 1
const IN_RIGHT := 2
const IN_ACTION := 4
const IN_CLIP_DONE := 8
const STRAIGHT := 2
const FIRES := [0x84, 0x85, 0x94, 0x95, 0xA6, 0x81, 0xBA, 0xBB, 0xBF]
const EARLY_MS := 5000

static var ext_loaded := false
static var ext_err := ""

var rt                      # the PadModes runtime (pad_modes.gd)
var m: Dictionary
var v: Dictionary
var vm = null
var btn := [-1, -1, -1]
var t0 := 0.0
var began := 0.0
var steps := 0
var frames := 0
var draw_us := 0
var last_sub := -1
var last_in := 0
var nchg := 0
var clip := -1
var clip_step := 0
var clip_done := false
var player: VideoStreamPlayer = null
var layer: CanvasLayer = null
var rect: TextureRect = null
var tex: ImageTexture = null
var fw := 0
var fh := 0
var count := {}
var early := {}
var last := {}
var gate_t0 := 0
var flippers_were := false
var fx: AudioStreamPlayer = null
var bed: AudioStreamPlayer = null
var replay := false
var rec := PackedByteArray()
var holds := []
var held := false
var held_at := -1
var ended := false
var tot_at := 0.0               # PAD-1849: the play is over and its total is up since (s), else 0
var tot_word := ""
var res_score := 0               # PAD-2369: the play's own score, and all it paid
var res_paid := 0
var start_paid := 0              # the start award the play paid: its total counts it, as Stern's
var tot_box: Control = null
const TOTAL_MS := 3000
const TOTAL_FADE_MS := 250


static func read_files(d: String, slug: String) -> Dictionary:
	var cfg := d.path_join(slug + ".vmcfg")
	if not FileAccess.file_exists(cfg) or not FileAccess.file_exists(d.path_join(slug + ".vmpack")):
		return {"slug": slug, "err": "no %s.vmcfg / .vmpack in the mode folder (build it in the app)" % slug}
	var out := {"slug": slug, "err": "", "title": slug, "seed": 1, "buttons": ["", "", ""], "pay": [1, 0, 0],
				"pics": 0, "sounds": {}, "clips": {}}
	var f := FileAccess.open(cfg, FileAccess.READ)
	while not f.eof_reached():
		var line := f.get_line().strip_edges()
		if line == "" or line.begins_with("#"):
			continue
		var w := line.split(" ", false)
		match w[0]:
			"title": out["title"] = line.substr(5).strip_edges()
			"seed": out["seed"] = int(w[1])
			"buttons":
				for i in range(3):
					out["buttons"][i] = "" if i + 1 >= w.size() or w[i + 1] == "-" else w[i + 1]
			"pay":
				if w.size() > 3:
					out["pay"] = [maxi(1, int(w[1])), int(w[2]), int(w[3])]
			"pic": out["pics"] += 1
			"sound":
				if w.size() >= 4:
					out["sounds"][int(w[1])] = [w[2], w[3]]
			"clip":
				if w.size() >= 3:
					out["clips"][int(w[1])] = w[2]
	return out


static func load_ext(here: String) -> bool:
	if ext_loaded:
		return true
	if ClassDB.class_exists("PadVM"):
		ext_loaded = true
		return true
	var st = GDExtensionManager.load_extension(here.path_join("padvm.gdextension"))
	ext_loaded = ClassDB.class_exists("PadVM")
	if not ext_loaded:
		ext_err = "GDExtensionManager.load_extension said %s and no PadVM class" % st
	return ext_loaded


func begin(runtime, mode: Dictionary) -> bool:
	rt = runtime
	m = mode
	v = mode["vmode"]
	if not load_ext(rt.here):
		rt.plog("%s: not started: the engine did not load (%s)" % [m["name"], ext_err])
		return false
	vm = ClassDB.instantiate("PadVM")
	var prefix: String = rt.dir.path_join(v["slug"])
	var err: int = vm.call("open", prefix)
	if err != 0:
		rt.plog("%s: not started: the engine refused its pack or pictures (%d)" % [m["name"], err])
		return false
	var seed: int = v["seed"]
	var level := 0
	var offset := 14
	var rp := prefix + ".replay"
	if FileAccess.file_exists(rp):
		var w := FileAccess.get_file_as_string(rp).split(" ", false)
		for i in range(w.size() - 1):
			var k := w[i].strip_edges()
			if k == "seed": seed = int(w[i + 1])
			elif k == "level": level = int(w[i + 1])
			elif k == "offset": offset = int(w[i + 1])
		rec = FileAccess.get_file_as_bytes(prefix + ".inputs")
		if FileAccess.file_exists(prefix + ".holds"):
			for x in FileAccess.get_file_as_string(prefix + ".holds").replace(",", " ").split(" ", false):
				if x.strip_edges().is_valid_int():
					holds.append(int(x))
		replay = rec.size() > 0
		rt.plog("vm %s: replay of %d steps, %d hold(s)" % [v["slug"], rec.size(), holds.size()])
	rt.hb_release("a video mode starts")      # PAD-2367: the game waits either way
	if rt.host == "cooper" and not rt.vm_hook_coils(self):
		return false
	vm.call("start", seed, level, offset)
	for i in range(3):
		btn[i] = rt.find_switch(v["buttons"][i]) if v["buttons"][i] != "" else -1
	process_priority = -100000          # before the Warden's _process: its queue filtered before it sends
	process_mode = Node.PROCESS_MODE_ALWAYS
	rt.add_child(self)
	gate_t0 = Time.get_ticks_msec()
	flippers_were = rt._Flippers.flippers_enabled
	rt._Flippers.disable()
	_overlay()
	t0 = Time.get_ticks_msec() / 1000.0
	began = t0
	start_paid = 0
	if v["pay"][2] > 0:
		start_paid = rt._award(v["pay"][2])
		m["total"] += start_paid
	rt.plog("vm %s: begins - %s, seed %d level %d, %d picture sheet(s); ball held (the game's coil calls held back); flippers off (were %s); buttons %s; %s; frame %dx%d" % [
		v["slug"], v["title"], seed, level, v["pics"], "on" if flippers_were else "off",
		"%s=%d %s=%d %s=%d" % [v["buttons"][0], btn[0], v["buttons"][1], btn[1], v["buttons"][2], btn[2]],
		"buttons from the replay" if replay else "the cabinet's buttons", fw, fh])
	return true


func _overlay() -> void:
	var vs := get_viewport().get_visible_rect().size
	var s := minf(vs.x / 1360.0, vs.y / 768.0)
	var k := 1.0 / s if s > 1.0 else 1.0
	fw = maxi(16, int(round(vs.x * k)))
	fh = maxi(16, int(round(vs.y * k)))
	layer = CanvasLayer.new()
	layer.layer = 200                    # over the game and the modes' panel (128)
	rect = TextureRect.new()
	rect.set_anchors_preset(Control.PRESET_FULL_RECT)
	rect.stretch_mode = TextureRect.STRETCH_SCALE
	rect.expand_mode = TextureRect.EXPAND_IGNORE_SIZE
	rect.visible = false
	layer.add_child(rect)
	player = VideoStreamPlayer.new()
	player.set_anchors_preset(Control.PRESET_FULL_RECT)
	player.expand = true
	player.visible = false
	player.finished.connect(func(): clip_done = true)
	layer.add_child(player)
	fx = AudioStreamPlayer.new()
	bed = AudioStreamPlayer.new()
	bed.finished.connect(_bed_done)
	layer.add_child(fx)
	layer.add_child(bed)
	rt.add_child(layer)


func _bed_done() -> void:          # a bed plays on until the engine changes it
	if bed.stream != null and not ended:
		bed.play()


# the Warden's queue, coil-firing messages taken out (the last kept per coil)
var state := {}                # Barrels of Fun: coil -> the call that left it on or armed it (coil_ask)


# true: the call is held back. Pulses and holds count as Looney's messages do; what turns a coil off always passes
func coil_ask(what: String, args: Array) -> bool:
	if ended:
		return false
	var c: int = int(args[0]) if not args.is_empty() else -1      # -1: the slings, all of them
	if what in ["turn_off", "release_hold", "manual_disable", "disable_coil", "disable_slings"]:
		state.erase(c)
		return false
	if what in ["turn_on", "endless_hold", "manual_enable", "enable_slings"]:
		state[c] = [what, args]
	if c >= 0:
		count[c] = count.get(c, 0) + 1
		if Time.get_ticks_msec() - gate_t0 < EARLY_MS:
			early[c] = early.get(c, 0) + 1
		last[c] = [what, args]
	return true


func _gate() -> void:
	if rt.host == "cooper":
		return
	var q: Array = rt._Hw.outbound_message_queue
	if q.is_empty():
		return
	var keep := []
	var now := Time.get_ticks_msec()
	for msg in q:
		if msg is Array and msg.size() >= 3 and int(msg[0]) == rt._Hw.TX and int(msg[1]) in FIRES \
				and not (int(msg[1]) == 0x83 and (msg.size() < 4 or int(msg[3]) == 0)):
			var c := int(msg[2])
			count[c] = count.get(c, 0) + 1
			if now - gate_t0 < EARLY_MS:
				early[c] = early.get(c, 0) + 1
			last[c] = msg
		elif msg is Array and msg.size() >= 4 and int(msg[0]) == rt._Hw.TX and int(msg[1]) == 0x83:
			if int(msg[3]) != 0:
				var c2 := int(msg[2])
				count[c2] = count.get(c2, 0) + 1
				last[c2] = msg
			else:
				keep.append(msg)
		else:
			keep.append(msg)
	rt._Hw.outbound_message_queue = keep


func _buttons() -> int:
	var b := 0
	var st: Array = rt._Hw.switch_states
	for i in range(3):
		var n: int = btn[i]
		if n >= 0 and n < st.size() and int(st[n]) == 1:
			b |= [IN_LEFT, IN_RIGHT, IN_ACTION][i]
	return b


func _holding() -> bool:
	var prefix: String = rt.dir.path_join(v["slug"])
	if held:
		var go := FileAccess.get_file_as_string(prefix + ".go").strip_edges() if FileAccess.file_exists(prefix + ".go") else ""
		if go != str(held_at):
			return true
		held = false
		t0 = Time.get_ticks_msec() / 1000.0 - steps / 60.0
		rt.plog("vm %s: goes on from step %d" % [v["slug"], vm.call("info", 0)])
		return false
	var sn: int = vm.call("info", 0)
	if sn in holds:
		holds.erase(sn)
		held = true
		held_at = sn
		rt.plog("vm %s: held at step %d" % [v["slug"], sn])
		return true
	return false


func _process(_delta: float) -> void:
	if ended or vm == null:
		return
	_gate()
	var now := Time.get_ticks_msec() / 1000.0
	if tot_at > 0.0:                 # the total on the last frame, then the game has its screen back
		var ms := (now - tot_at) * 1000.0
		tot_box.modulate.a = minf(1.0, ms / TOTAL_FADE_MS)
		if ms >= TOTAL_MS:
			finish(tot_word, false)
			rt.end_video(m, tot_word)
		return
	var due := int((now - t0) * 60.0)
	var more := 1
	for k in range(4):
		if steps >= due or more == 0:
			break
		if replay and _holding():
			break
		var inp := 0
		if replay:
			if steps >= rec.size():
				finish("out of replayed buttons", false)
				rt.end_video(m, "lost")
				return
			inp = rec[steps]
		else:
			inp = _buttons()
			if clip >= 0 and (clip_done or (not player.visible and int(vm.call("info", 0)) - clip_step >= 120)):
				inp |= IN_CLIP_DONE
			if (inp & 7) != last_in and nchg < 64:
				nchg += 1
				rt.plog("vm %s: step %d buttons %s%s%s" % [v["slug"], vm.call("info", 0), "L" if inp & 1 else "-",
					"R" if inp & 2 else "-", "A" if inp & 4 else "-"])
			last_in = inp & 7
		more = vm.call("step", inp)
		steps += 1
		_cues()
		_events()
	if not held and steps + 4 < due:
		t0 = now - steps / 60.0
	if more == 0:
		var o: int = vm.call("info", 2)
		var pts: int = int(vm.call("info", 1)) * int(v["pay"][0])
		if pts < v["pay"][1]:
			pts = v["pay"][1]
		var paid: int = rt._award(pts) if pts > 0 else 0
		m["total"] += paid
		res_score = int(vm.call("info", 1))      # PAD-2369: for the blocks
		res_paid = start_paid + paid
		rt.plog("vm %s: pays %d (%d x %d)" % [v["slug"], paid, vm.call("info", 1), v["pay"][0]])
		var word := "won" if o == 1 else "lost"
		_draw()
		_total(start_paid + paid, word)
		return
	_draw()


func _draw() -> void:
	var sn: int = vm.call("info", 0)
	# frame(): the newest list to the drawing thread when the engine has stepped, and the last finished frame
	var px: PackedByteArray = vm.call("frame", fw, fh, 0 if int(vm.call("info", 3)) != 0 else STRAIGHT)
	if px.size() == fw * fh * 4 and not player.visible:
		var img := Image.create_from_data(fw, fh, false, Image.FORMAT_RGBA8, px)
		if tex == null:
			tex = ImageTexture.create_from_image(img)
			rect.texture = tex
		else:
			tex.update(img)
		rect.visible = true
		frames += 1
		draw_us += int(vm.call("info", 8))
		if frames == 1:
			rt.plog("vm %s: first frame at step %d, drawn in %.2f ms (%dx%d)" % [v["slug"], sn, vm.call("info", 8) / 1000.0, fw, fh])


func _cues() -> void:
	for i in range(int(vm.call("info", 7))):
		var snd: int = vm.call("cue", i, 0)
		var op: int = vm.call("cue", i, 1)
		var did := "NOT on this machine"
		if op == 0 and v["sounds"].has(snd):
			var st = rt._stream(v["sounds"][snd][1])
			if st != null:
				fx.stream = st
				fx.play()
				did = "played"
		elif op == 1 and v["sounds"].has(snd):
			var st2 = rt._stream(v["sounds"][snd][1])
			if st2 != null:
				bed.stream = st2
				bed.play()
				did = "the music"
		elif op == 2:
			bed.stop()
			bed.stream = null
			did = "quiet"
		rt.plog("vm sound: step %d: cue %d op %d -> %s" % [int(vm.call("info", 0)) - 1, snd, op, did])


func _events() -> void:
	for i in range(int(vm.call("info", 6))):
		var t: int = vm.call("ev", i, 0)
		var a: int = vm.call("ev", i, 1)
		var b: int = vm.call("ev", i, 2)
		var c: int = vm.call("ev", i, 3)
		var sn: int = vm.call("info", 0)
		match t:
			1:
				clip = a
				clip_step = sn
				clip_done = false
				player.stop()
				player.visible = false
				if not replay and v["clips"].has(a):
					var path: String = rt.dir.path_join(v["clips"][a])
					var stream = load(path) if ResourceLoader.exists(path) else null
					if stream == null:
						var vt := VideoStreamTheora.new()
						vt.file = path
						stream = vt
					player.stream = stream
					player.visible = true
					player.play()
				rt.plog("vm %s: step %d clip %d %s" % [v["slug"], sn, a, "plays full screen" if player.visible
					else ("(the replay says when it ends)" if replay else "has no file: its card stands 2 s")])
			2:
				rt.plog("vm %s: step %d clip %d %s" % [v["slug"], sn, a, "skipped" if b else "ended"])
				clip = -1
				player.stop()
				player.visible = false
			3: rt.plog("vm %s: step %d phase %d starts (try %d)" % [v["slug"], sn, a, b + 1])
			4: rt.plog("vm %s: step %d phase %d WON, health %d" % [v["slug"], sn, a, c])
			5: rt.plog("vm %s: step %d phase %d LOST, %d tries left" % [v["slug"], sn, a, b])
			12: rt.plog("vm %s: step %d FINISHED %s, score %d" % [v["slug"], sn, "WON" if a else "LOST", b])


# n with a comma every three digits
static func commas(n: int) -> String:
	var d := str(absi(n))
	var out := ""
	while d.length() > 3:
		out = "," + d.substr(d.length() - 3) + out
		d = d.substr(0, d.length() - 3)
	return ("-" if n < 0 else "") + d + out


static func _even(x: float) -> float:
	return 2.0 * roundf(x / 2.0)


# PAD-1849 (Stern's own is PAD-1835): the play's last frame stays up for TOTAL_MS with a band across its middle,
# "TOTAL" over the points it paid, fading in over TOTAL_FADE_MS
func _total(paid: int, word: String) -> void:
	player.stop()
	player.visible = false
	bed.stop()
	var vs := get_viewport().get_visible_rect().size
	# every edge on a whole screen pixel: the game's 1280 x 720 is stretched to the screen (1.5x on 1920 x 1080), and a
	# rect on a part pixel draws its two triangles a row apart (a stepped edge). Even game pixels are whole screen
	# pixels at 1x, 1.5x, 2x and 3x.
	var y0 := _even(vs.y * 0.32)
	var e := maxf(2.0, _even(vs.y * 0.006))
	var bh := _even(vs.y * 0.36)
	tot_box = Control.new()
	tot_box.set_anchors_preset(Control.PRESET_FULL_RECT)
	tot_box.mouse_filter = Control.MOUSE_FILTER_IGNORE
	tot_box.modulate.a = 0.0
	var band := ColorRect.new()
	band.color = Color(0, 0, 1.0 / 255.0, 0.78)
	band.position = Vector2(0, y0)
	band.size = Vector2(vs.x, bh)
	tot_box.add_child(band)
	for y in [y0, y0 + bh - e]:
		var edge := ColorRect.new()
		edge.color = Color8(255, 210, 40)
		edge.position = Vector2(0, y)
		edge.size = Vector2(vs.x, e)
		tot_box.add_child(edge)
	var rows := [["TOTAL", Color.WHITE, 0.08, 0.26], [commas(paid), Color8(255, 210, 40), 0.36, 0.52]]
	for r in rows:
		var l := Label.new()
		l.text = r[0]
		l.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
		l.vertical_alignment = VERTICAL_ALIGNMENT_CENTER
		l.add_theme_color_override("font_color", r[1])
		l.add_theme_font_size_override("font_size", maxi(8, int(bh * r[3] * 0.8)))
		l.position = Vector2(0, y0 + bh * r[2])
		l.size = Vector2(vs.x, bh * r[3])
		tot_box.add_child(l)
	layer.add_child(tot_box)
	tot_word = word
	tot_at = Time.get_ticks_msec() / 1000.0
	rt.plog("vm %s: the play is over (%s): its total, %d points, stays on its last frame for %d ms" % [v["slug"],
		word, paid, TOTAL_MS])


# the coil named after the holder that started the play (its switch "vuk" -> Coils.VUK), else -1
func named_coil() -> int:
	if m["start"].is_empty():
		return -1
	var stem: String = str(rt._Switches.items[m["start"][0]].name).to_lower().replace("_", "")
	var consts: Dictionary = rt.own_consts(rt._Coils)
	for k in consts:
		var n := str(k).to_lower().replace("_", "")
		if typeof(consts[k]) == TYPE_INT and (n == stem or (stem.length() >= 3 and n.contains(stem))):
			return int(consts[k])
	return -1


func holder_coil() -> int:
	var best := -1
	for c in early:
		if best < 0 or early[c] > early[best]:
			best = c
	if best < 0:
		for c in count:
			if best < 0 or count[c] > count[best]:
				best = c
	return best


func finish(why: String, outside: bool) -> void:
	if ended:
		return
	ended = true
	var lo: int = vm.call("info", 4)
	var hi: int = vm.call("info", 5)
	rt.plog("vm %s: END steps=%d hash=%08x%08x outcome=%d score=%d (%s)" % [v["slug"], vm.call("info", 0), hi, lo,
		vm.call("info", 2), vm.call("info", 1), why])
	var parts := PackedStringArray()
	for c in count:
		parts.append("coil %d x%d" % [c, count[c]])
	var asked := ", ".join(parts)
	var kick := "; the game asked to fire nothing while it held"
	var named := named_coil()
	var hc := named if named >= 0 else holder_coil()
	if rt.host == "cooper":
		rt.vm_hook_coils(rt if rt.al_gate else null)
		for c in state:
			if c != hc:
				rt._Coils.callv(state[c][0], state[c][1])
	if hc >= 0 and last.has(hc):
		if rt.host == "cooper":
			rt._Coils.callv(last[hc][0], last[hc][1])
		else:
			rt._Hw.outbound_message_queue.append(last[hc])
		kick = "; the game asked to fire %s while it held; coil %d fired now (the ball kicked out)" % [asked, hc]
	elif hc >= 0:
		rt._Coils.pulse(hc)
		kick = "; the game asked to fire %s while it held; its holder's coil %d pulsed (the ball kicked out)" % [
			asked if asked != "" else "nothing", hc]
	var tilt := outside and why.contains("tilt")
	if flippers_were and not tilt:
		rt._Flippers.enable()
	player.stop()
	layer.queue_free()
	vm.call("close")
	rt.plog("vm %s: ended - %s%s; flippers %s; %d frames drawn, %.2f ms a frame on average on the drawing thread; %.1f s" % [
		v["slug"], why, kick, "back" if flippers_were and not tilt else ("left to the game" if tilt else "were off before"),
		frames, (draw_us / 1000.0 / frames) if frames > 0 else 0.0, Time.get_ticks_msec() / 1000.0 - began])
	queue_free()
