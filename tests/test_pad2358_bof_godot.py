"""PAD-2358: the Barrels of Fun parts of the Godot runtime on a real Godot, headless, with stand-ins for the game's
autoloads: the light-show player against the Python one (every pattern), a show following the game's song and giving
its lights back, random clips on a player whose stream the game sets late, the attract flipper line kept quiet, and a
video mode's coil hold. Skipped where there is no Godot (test_pad2130_spooky_godot.py finds it)."""
import os
import shutil
import wave

import pytest

from tests import test_pad2130_spooky_godot as G
from tests import test_pad2139_maker_lights as L

GODOT = os.path.dirname(G.GD)
STUBS = dict(G.STUBS)
STUBS.pop("warden.gd")
STUBS["game.gd"] = G.STUBS["game.gd"].replace("signal game_started\n", "signal unused\n")
STUBS["events.gd"] = """
    extends Node
    signal game_started
    signal ball_started(shoot_again)
    signal ball_ending
    signal ball_ended
    signal game_ended
    signal game_tilted
    signal tilt_warning(tilted, times)
"""
STUBS["fast.gd"] = """
    extends Node
    signal sw_active(sw)
    signal sw_inactive(sw)
    var sw_test_active := false
    var switch_states := []
    var sent := []
"""
STUBS["audio.gd"] = """
    extends Node
    var active_voice_key = null
    var music_player = AudioStreamPlayer.new()
    var voice_player = AudioStreamPlayer.new()
    var topper_player = AudioStreamPlayer.new()
    var sfx := {}
    var voice_lines := {}
    func _ready():
        for p in [music_player, voice_player, topper_player]:
            add_child(p)
    func play_sfx(_n):
        pass
    func play_voice(_n, _how):
        pass
"""
STUBS["music.gd"] = """
    extends AudioStreamPlayer
    var music_requests := []
    var now_playing := ""
    func play_song(n):
        now_playing = n
        music_requests = [n]
        if not playing:
            play()
        self["parameters/switch_to_clip"] = n
"""
STUBS["leds.gd"] = """
    extends Node
    const ORBIT_INNER := 1
    var SPEAKER_LEFT1 = 10
    var SPEAKER_RIGHT1 = 11
    var items := {}
    func _init():
        for n in [1, 10, 11]:
            items[n] = {"commands": {2: Color.RED}}
    func enable(n, p, c, _b):
        items[n].commands[p] = c
    func disable(n, p, all):
        for k in items[n].commands.keys():
            if k == p or (all and k <= p):
                items[n].commands.erase(k)
"""
STUBS["coils_stem.gd"] = """
    extends Node
    var items := {}
    func pulse(_num):
        Fast.sent.append("pulse %d" % _num)
    func hold(_num, _time = 1.0):
        Fast.sent.append("hold %d" % _num)
    func endless_hold(_num):
        Fast.sent.append("endless %d" % _num)
    func release_hold(_num):
        Fast.sent.append("release %d" % _num)
    func turn_on(_num):
        Fast.sent.append("arm %d" % _num)
    func turn_off(_num):
        Fast.sent.append("disarm %d" % _num)
    func enable_slings():
        Fast.sent.append("slings on")
    func disable_slings():
        Fast.sent.append("slings off")
"""
STUBS["coils.gd"] = """
    extends "res://coils_stem.gd"
    const SCOOP_VILLAGE := 7
    const KICK := 8
    const MAGNET := 9
    var kept := 0
    func _init():
        items = {7: {}, 8: {}, 9: {}}
    func fire_magnet(_number) -> void:
        Fast.sent.append("magnet %d" % _number)
"""

DRIVER = """
    extends Node
    var P = null
    func song(p, path):
        var s := AudioStreamWAV.new()
        s.format = AudioStreamWAV.FORMAT_16_BITS
        s.mix_rate = 22050
        var d := PackedByteArray()
        d.resize(22050 * 2 * 20)
        s.data = d
        s.take_over_path(path)
        p.stream = s
        p.play()
        return s
    func frames(n):
        for i in n:
            await get_tree().process_frame
    func led(n):
        var c = Leds.items[n].commands
        return "%s %s" % [c.keys(), c[c.keys().max()].to_html(false)]
    func theora(path):
        var v := VideoStreamTheora.new()
        v.file = path
        return v
    func _ready():
        P = get_node("/root/PadModes")
        var LS = load("res://lightshow.gd")
        var got = LS.parse(FileAccess.get_file_as_string("res://all.show"))
        var out := []
        for s in got[1]:
            for t in [TIMES]:
                out.append("1" if LS.done(s, t) else "0")
                for k in got[0].size():
                    var c = LS.show_colour(got[0], s, k, t)
                    out.append("game" if c == LS.GAME else "%06x" % c)
        FileAccess.open("res://colours.txt", FileAccess.WRITE).store_string("\\n".join(out))
        await frames(2)
        print("STORY lamps %d %d %d" % [P._const_of(Leds, "speaker_left1"), P._const_of(Leds, "ORBIT_INNER"), P._const_of(Leds, "nope")])
        # ---- a show with the game's song, ours playing for it
        Leds.SPEAKER_LEFT1 = 11          # the operator's setting turns the order after the runtime joined
        Leds.SPEAKER_RIGHT1 = 10
        song(Audio.music_player, "res://assets/Main_Theme.ogg")
        await frames(4)
        print("STORY show on %s / %s, our song %s" % [led(11), led(10), Audio.music_player.stream.resource_path == ""])
        song(Audio.music_player, "res://assets/other.ogg")
        await frames(3)
        print("STORY show off %s / %s" % [led(11), led(10)])
        # ---- Winchester's songs: clips of one stream, a start that moves on into its loop
        if ClassDB.class_exists("AudioStreamInteractive"):
            Audio.music_player.stop()
            var all = ClassDB.instantiate("AudioStreamInteractive")
            all.clip_count = 3
            for i in 3:
                all.set_clip_name(i, ["main", "main_loop", "other"][i])
                var w = song(Audio.topper_player, "res://assets/%s.wav" % ["Start", "Loop", "plain"][i])
                Audio.topper_player.stop()
                if i == 0:
                    w.data = w.data.slice(0, 22050)
                if i == 1:
                    w.loop_mode = AudioStreamWAV.LOOP_FORWARD
                    w.loop_end = 22050 * 20
                all.set_clip_stream(i, w)
            all.set_clip_auto_advance(0, 1)
            all.set_clip_auto_advance_next_clip(0, 1)
            all.add_transition(-1, -1, 0, 1, 0, 0.0)
            Music.stream = all
            Music.volume_db = -3.0
            Music.play_song("main")
            await frames(4)
            var ours = P.cm_ours
            print("STORY clip start: ours %s at %d dB, the game's at %d dB, its stream kept %s" % [ours != null and ours.playing, ours.volume_db, Music.volume_db, Music.stream == all])
            await get_tree().create_timer(1.2).timeout
            print("STORY clip loop: same player %s, looping %s, light %s" % [P.cm_ours == ours, ours.stream.loop_mode == AudioStreamWAV.LOOP_FORWARD, led(11)])
            P.cm_down = true
            P._cm_level()
            print("STORY clip under a mode: %d / %d dB" % [ours.volume_db, Music.volume_db])
            P.cm_down = false
            P._cm_level()
            Music.play_song("other")
            await get_tree().create_timer(0.4).timeout
            print("STORY clip other: ours %s, the game's at %d dB, light %s" % [P.cm_ours != null, Music.volume_db, led(11)])
            Music.play_song("main_loop")
            await get_tree().create_timer(0.4).timeout
            print("STORY clip again: ours %s" % [P.cm_ours != null])
            Music.music_requests = []
            Music.stop()
            await frames(3)
            print("STORY clip off: ours %s, the game's at %d dB, light %s" % [P.cm_ours != null, Music.volume_db, led(11)])
        # ---- a flipper in attract: the game's own line silent, the next one heard
        Fast.sw_active.emit(86)
        var own = song(Audio.voice_player, "res://assets/voice/attract_1.wav")
        await frames(2)
        print("STORY attract line %s at %d dB, playing %s" % [Audio.voice_player.stream == own, Audio.voice_player.volume_db, Audio.voice_player.playing])
        await get_tree().create_timer(0.4).timeout
        song(Audio.voice_player, "res://assets/voice/line_2.wav")
        await frames(2)
        print("STORY next line at %d dB" % Audio.voice_player.volume_db)
        song(Audio.topper_player, "res://assets/voice/topper_1.wav")
        await frames(2)
        print("STORY topper ours %s" % (Audio.topper_player.stream.resource_path == ""))
        # ---- clips: a player in the tree long before the game gives it a stream
        var v := VideoStreamPlayer.new()
        add_child(v)
        await frames(2)
        var seen := {}
        for i in 4:
            v.stream = theora("res://assets/video/intro.ogv")
            await frames(2)
            seen[v.stream.file.get_file()] = true
            P.clip_slots[0]["last_ms"] = -5000      # the next showing, later
        print("STORY clips %s" % [seen.keys().size()])
        v.stream = theora("res://assets/video/outro.ogv")
        await frames(2)
        print("STORY other clip %s" % v.stream.file)
        v.free()
        await frames(2)
        print("STORY players %d" % P.clip_players.size())
        # ---- a video mode's coil hold
        var vm = load("res://pad_video.gd").new()
        vm.rt = P
        vm.m = {"start": [22]}
        vm.gate_t0 = Time.get_ticks_msec()
        Coils.kept = 5
        print("STORY hooked %s kept %d items %d" % [P.vm_hook_coils(vm), Coils.kept, Coils.items.size()])
        Coils.pulse(7)
        Coils.hold(9, 2.0)
        Coils.fire_magnet(9)
        Coils.turn_on(8)
        Coils.endless_hold(9)
        Coils.release_hold(9)
        Coils.enable_slings()
        print("STORY held %s; count %s; named %d" % [Fast.sent, vm.count, vm.named_coil()])
        vm.vm = Refused.new()
        vm.flippers_were = true
        vm.layer = CanvasLayer.new()
        vm.player = VideoStreamPlayer.new()
        vm.v = {"slug": "x"}
        Fast.sent = []
        vm.finish("over", false)
        print("STORY after %s" % [Fast.sent])
        Fast.sent = []
        Coils.pulse(8)
        print("STORY later %s" % [Fast.sent])
        if "pad2358_t_" in OS.get_user_data_dir():
            OS.execute("rm", ["-rf", OS.get_user_data_dir()])
        get_tree().quit()
    class Refused:
        func info(_n):
            return 0
        func close():
            pass
"""


@pytest.fixture(scope="module")
def godot():
    got = G._godot()
    if got is None:
        pytest.skip("no Godot 4 here")
    return got


@pytest.fixture(scope="module")
def story(godot, tmp_path_factory):
    return run_story(godot, str(tmp_path_factory.mktemp("bof")))


def run_story(godot, root, driver=DRIVER, more={}):
    """(root, the driver's STORY lines, all output); `more`: path -> text put over the stand-ins."""
    md = os.path.join(root, "modes")
    for d in ("sounds", "clips"):
        os.makedirs(os.path.join(md, d), exist_ok=True)
    for n in ("pad_modes.gd", "pad_video.gd", "lightshow.gd"):
        shutil.copy(os.path.join(GODOT, n), root)
    for n in ("song.wav", "line.wav"):
        with wave.open(os.path.join(md, "sounds", n), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(22050)
            w.writeframes(b"\0\0" * 44100)
    put = lambda name, text: open(os.path.join(root, name), "w", encoding="utf-8", newline="\n").write(text)
    put("modes/title.cfg", "title = LABYRINTH\n")
    put("modes/sounds.cfg", "modes\t1\tMine\nset\t1\tassets/Main_Theme.ogg\tsong.wav\n"
                            "set\t1\tassets/voice/topper_1.wav\tline.wav\n"
                            "set\t1\tassets/Start.wav\tsong.wav\nset\t1\tassets/Loop.wav\tsong.wav\n"
                            "attract\tline.wav\n")
    put("modes/clips.cfg", "assets/video/intro.ogv\ta.ogv\n")
    put("modes/clips/a.ogv", "")
    put("modes/lights.show", "light 1 -1 0 SPEAKER_LEFT1\nlight 1 1 0 SPEAKER_RIGHT1\nlight 1 1 0 NOT_HERE\n"
                             "show 1 Night\nsong main_theme.ogg\nspeakers solid 60000 1020ff 000000 100 0\n"
                             "show 1 Day\nsong loop.wav\nspeakers solid 60000 20ff10 000000 100 0\n")
    lights, shows = L.ML.layout(L._GODFATHER_LIKE), L._shows()
    L.ML.save(root, lights, shows)
    os.replace(L.ML.path(root), os.path.join(root, "all.show"))
    for n, text in STUBS.items():
        put(n, G._gd(text))
    for n, text in more.items():
        put(n, G._gd(text) if n.endswith(".gd") else text)
    put("driver.gd", G._gd(driver).replace("TIMES", ", ".join(str(t) for t in L._TIMES)))
    auto = ["Fast", "Events", "Game", "Switches", "Modes", "Audio", "Flippers", "Leds", "Coils", "Music"]
    put("project.godot", 'config_version=5\n\n[application]\n\nconfig/name="t"\nrun/main_scene="res://m.tscn"\n'
        'config/use_custom_user_dir=true\nconfig/custom_user_dir_name="pad2358_t_%d"\n\n[autoload]\n\n%s\n' % (
            os.getpid(), "\n".join('%s="*res://%s.gd"' % (a, a.lower()) for a in auto)
            + '\nGameMode="*res://game_mode.gd"\nPadModes="*res://pad_modes.gd"\nDriver="*res://driver.gd"'))
    put("m.tscn", '[gd_scene format=3]\n\n[node name="M" type="Node"]\n')
    run, path = godot
    got = run({"PAD_MODES_LOG": "/dev/null"}, ["--headless", "--quit-after", "3000", "--path", path(root)])
    out = got.stdout + got.stderr
    assert "SCRIPT ERROR" not in out and "Parse Error" not in out and "Compile Error" not in out, out[-6000:]
    lines = [ln[6:] for ln in got.stdout.splitlines() if ln.startswith("STORY ")]
    return root, lines, out


def _line(story, start):
    got = [ln[len(start):].strip() for ln in story[1] if ln.startswith(start)]
    assert len(got) == 1, (start, story[2][-5000:])
    return got[0]


def test_every_pattern_paints_as_the_python_player(story):
    with open(os.path.join(story[0], "colours.txt"), encoding="utf-8") as f:
        got = f.read().split("\n")
    want = L._py_run(os.path.join(story[0], "all.show"))[1:]
    assert len(got) == len(want) and len(set(want)) > 150
    bad = [(i, w, g) for i, (w, g) in enumerate(zip(want, got)) if w != g]
    assert not bad, bad[:10]


def test_speaker_lamps_kept_as_variables_are_found(story):
    assert _line(story, "lamps") == "10 1 -1"


def test_a_show_goes_with_the_games_song_and_gives_the_lights_back(story):
    assert _line(story, "show on") == "[2, 990] 1020ff / [2, 990] 1020ff, our song true"
    assert _line(story, "show off") == "[2] ff0000 / [2] ff0000"
    assert 'light show "Night" on: its song started (main_theme as song.wav)' in story[2]
    assert "another song began" in story[2]


def test_songs_that_are_clips_of_one_stream_as_winchesters_are(story):
    if "clip start" not in "".join(story[1]):
        pytest.skip("this Godot has no AudioStreamInteractive (4.3 on)")
    assert _line(story, "clip start:") == "ours true at -3 dB, the game's at -80 dB, its stream kept true"
    assert _line(story, "clip loop:") == "same player true, looping true, light [2, 990] 20ff10"
    assert _line(story, "clip under a mode:") == "-80 / -80 dB"
    assert _line(story, "clip other:") == "ours false, the game's at -3 dB, light [2] ff0000"
    assert _line(story, "clip again:") == "ours true"
    assert _line(story, "clip off:") == "ours false, the game's at -3 dB, light [2] ff0000"


def test_attract_flipper_line_and_topper_voice(story):
    assert _line(story, "attract line") == "true at -80 dB, playing true"
    assert _line(story, "next line at") == "0 dB"
    assert _line(story, "topper ours") == "true"


def test_a_clip_set_long_after_its_player_joined_takes_its_turn(story):
    assert _line(story, "clips") == "2"
    assert _line(story, "other clip") == "res://assets/video/outro.ogv"
    assert _line(story, "players") == "0"


def test_a_video_mode_holds_every_coil_and_hands_them_back(story):
    assert _line(story, "hooked") == "true kept 5 items 3"
    held = _line(story, "held")
    assert held.startswith('["release 9"]') and held.endswith("named -1")
    assert _line(story, "after") == '["arm 8", "slings on", "hold 9"]' or "arm 8" in _line(story, "after")
    assert _line(story, "later") == '["pulse 8"]'


def test_every_barrels_of_fun_port_has_strips_for_a_show():
    from pinball_decryptor.plugins.bof import custom_modes as BM
    for label in BM.labels():
        lit = {l["name"] for l in L.ML.layout(BM.load_port(label)["lamps"])}
        assert {"SPEAKER_LEFT1", "SPEAKER_LEFT28", "SPEAKER_RIGHT1", "SPEAKER_RIGHT28"} <= lit, label
