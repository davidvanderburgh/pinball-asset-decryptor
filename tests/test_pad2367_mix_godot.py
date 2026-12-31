"""PAD-2367: auto_launch, hold_ball, game_sounds, music_duck and hud in the Godot runtime, on a real Godot with stand-ins
for a Barrels of Fun game (test_pad2358_bof_godot.py). Skipped where there is no Godot."""
import pytest

from tests import test_pad2130_spooky_godot as G
from tests import test_pad2358_bof_godot as B

MODES = """
    extends Node
    var all_modes := {}
    var modes := []
    var trough = Trough.new()
    class Trough:
        var num_balls_in_play := 1
        var shooter_switch := 30
        var auto_launch_allowed = true
        var num_balls_to_autoplunge := 0
        func set_num_to_autoplunge(n, _who):
            num_balls_to_autoplunge = n
        var launched := 0
        var ball_save_active := false
        func add_balls(_n):
            return true
        func start_ball_save(_s, _b = null, _c = null):
            pass
        func actually_launch():
            launched += 1
    func access(n):
        return trough if n == "trough" else null
    func add(_n):
        pass
"""
SWITCHES = """
    extends Node
    var on := {}
    var items := {22: {"name": "inlane_left"}, 18: {"name": "spinner"}, 30: {"name": "shooter_lane"}}
    func is_active(n):
        return on.get(n, false)
"""
COILS = B.STUBS["coils.gd"].replace("const MAGNET := 9", "const MAGNET := 9\n    const FLIPPER_LL := 3\n"
                                    "    const AUTOPLUNGER := 5")
DRIVER = """
    extends Node
    var P = null
    func mode(n):
        for m in P.all:
            if m["name"] == n:
                return m
    func bus(n):
        return AudioServer.get_bus_index(n)
    func add_bus(n):
        AudioServer.add_bus()
        AudioServer.set_bus_name(AudioServer.bus_count - 1, n)
    func music_db():
        var b: int = bus("music")
        return AudioServer.get_bus_effect(b, AudioServer.get_bus_effect_count(b) - 1).volume_db
    func _ready():
        P = get_node("/root/PadModes")
        for n in ["sfx", "music", "voice", "heavy_sfx"]:
            add_bus(n)
        AudioServer.set_bus_volume_db(bus("sfx"), -7.0)
        var c := AudioEffectCompressor.new()
        c.sidechain = "voice"
        AudioServer.add_bus_effect(bus("music"), c)
        AudioServer.add_bus_effect(bus("music"), AudioEffectCompressor.new())
        get_tree().root.size = Vector2i(1000, 500)
        Game.current_player = Game.new_player()
        Game.players = [Game.current_player]
        Game.gameplay_active = true
        Events.game_started.emit()
        Events.ball_started.emit(false)
        await get_tree().process_frame
        # ---- the sound
        var q = mode("Quiet")
        P._start(q)
        P.mx_tick(0.15)
        print("STORY half down %.1f" % AudioServer.get_bus_volume_db(bus("sfx")))
        P.mx_tick(0.2)
        print("STORY sfx muted %s at %.1f, voice muted %s" % [AudioServer.is_bus_mute(bus("sfx")),
            AudioServer.get_bus_volume_db(bus("sfx")), AudioServer.is_bus_mute(bus("voice"))])
        print("STORY ours on %s at %.1f, speech on %s" % [P.mx_bus("sfx"),
            AudioServer.get_bus_volume_db(bus("pad_sfx")), P.mx_bus("voice")])
        print("STORY dips %s %s" % [AudioServer.is_bus_effect_enabled(bus("music"), 0),
            AudioServer.is_bus_effect_enabled(bus("music"), 1)])
        P._sound_file(q, "sound_start", "sounds/line.wav")
        P.mx_tick(1.0)
        print("STORY under a callout %.1f, talking %s" % [music_db(), P.mx_talking()])
        P.mx_voices = []
        P.mx_tick(1.0)
        print("STORY after it %.1f" % music_db())
        P.b_heard(q, true)
        P.b_duck(q, 40)
        P.mx_tick(0.0)
        print("STORY blocks: sfx muted %s keep %.2f" % [AudioServer.is_bus_mute(bus("sfx")), q["mx_duck"]])
        P._stop(q, "the test")
        P.mx_tick(1.0)
        print("STORY over: sfx muted %s at %.1f, dips %s" % [AudioServer.is_bus_mute(bus("sfx")),
            AudioServer.get_bus_volume_db(bus("sfx")), AudioServer.is_bus_effect_enabled(bus("music"), 0)])
        # ---- the ball held
        Fast.sent = []
        P._start(mode("Hold"))
        Coils.pulse(7)
        Coils.pulse(3)
        Coils.pulse(5)
        Coils.endless_hold(9)
        Coils.release_hold(9)
        Coils.pulse(8)
        print("STORY held %s" % [Fast.sent])
        P._stop(mode("Hold"), "the test")
        print("STORY let go %s" % [Fast.sent])
        Fast.sent = []
        P._start(mode("Hold"))
        Coils.pulse(8)
        Game.timers_paused = true      # a ball in a hole: the game's own clocks wait, ours lets the ball go
        var left: float = mode("Hold")["left"]
        P._process(0.5)
        print("STORY held, the game's timers stopped: %.1f s gone" % (left - mode("Hold")["left"]))
        Game.timers_paused = false
        P.hb_at -= 61.0
        P.hb_tick()
        print("STORY a minute %s" % [Fast.sent])
        P._stop(mode("Hold"), "the test")
        # ---- the launch
        var t = Modes.trough
        P._start(mode("Multi"))
        Switches.on[30] = true
        P.al_tick()
        print("STORY at once %d" % t.launched)
        P.al_next -= 0.6
        P.al_tick()
        P.al_tick()
        print("STORY half a second later %d" % t.launched)
        P.al_next -= 2.6
        P.al_tick()
        print("STORY again %d" % t.launched)
        P._stop(mode("Multi"), "the test")
        P.al_next = 0.0
        P.al_tick()
        print("STORY not without the mode %d" % t.launched)
        P._start(mode("By hand"))
        P.al_tick()
        print("STORY by hand allowed %s launched %d" % [t.auto_launch_allowed, t.launched])
        P._stop(mode("By hand"), "the test")
        P.al_tick()
        print("STORY given back %s" % t.auto_launch_allowed)
        # PAD-2743: Looney Tunes' trough has no such flag, it counts the balls it launches itself
        t.auto_launch_allowed = null
        t.num_balls_to_autoplunge = 2
        P.al_tick()
        print("STORY its count left alone %d" % t.num_balls_to_autoplunge)
        P._start(mode("By hand"))
        P.al_tick()
        print("STORY its count %d, coil held %s, launched %d" % [t.num_balls_to_autoplunge, P.al_gate, t.launched])
        P._stop(mode("By hand"), "the test")
        P.al_tick()
        t.auto_launch_allowed = true
        # ---- the score's strip
        P._start(mode("Bar"))
        await get_tree().process_frame
        var h = mode("Bar")["media"][0]
        print("STORY bar %s %s clip %s picture %s %s" % [h.position, h.size, h.clip_contents,
            h.get_child(0).position, h.get_child(0).size])
        if "pad2358_t_" in OS.get_user_data_dir():
            OS.execute("rm", ["-rf", OS.get_user_data_dir()])
        get_tree().quit()
"""


def _cfg(name, *lines):
    return "\n".join(("name = " + name, "title = X", "start = spinner") + lines) + "\n"


def test_the_five_keys(tmp_path):
    godot = G._godot()
    if godot is None:
        pytest.skip("no Godot 4 here")
    from PIL import Image
    import io
    import os
    b = io.BytesIO()
    Image.new("RGB", (200, 100), (255, 0, 0)).save(b, "PNG")
    os.makedirs(str(tmp_path / "modes"))
    (tmp_path / "modes" / "p.png").write_bytes(b.getvalue())
    more = {
        "modes.gd": MODES, "switches.gd": SWITCHES, "coils.gd": COILS,
        "modes/title.cfg": "title = LABYRINTH\nhud_at = 0 80 100 20\n",
        "modes/quiet.mode": _cfg("Quiet", "sound_channel = speech", "game_sounds = speech", "music_duck = 50"),
        "modes/hold.mode": _cfg("Hold", "hold_ball = yes"),
        "modes/multi.mode": _cfg("Multi", "multiball = 2"),
        "modes/hand.mode": _cfg("By hand", "multiball = 2", "auto_launch = no"),
        "modes/bar.mode": _cfg("Bar", "hud = yes", "picture = p.png"),
    }
    _root, lines, out = B.run_story(godot, str(tmp_path), DRIVER, more)
    text = "\n".join(lines)
    print(text)
    for want in ("half down -13.0", "sfx muted true at -7.0, voice muted false", "ours on pad_sfx at -7.0, speech on voice",
                 "dips false true", "under a callout -6.0, talking true", "after it 0.0",
                 "blocks: sfx muted false keep 0.40", "over: sfx muted false at -7.0, dips true",
                 'held ["pulse 3", "release 9"]', 'let go ["pulse 3", "release 9", "pulse 7", "pulse 8"]',
                 "timers stopped: 0.5 s gone", 'a minute ["pulse 8"]', "at once 0", "half a second later 1", "again 2", "not without the mode 2",
                 "by hand allowed false launched 2", "given back true", "its count left alone 2", "its count 0, coil held false, launched 2",
                 "bar (0.0, 0.0) (1000.0, 400.0) clip true picture (0.0, 0.0) (1000.0, 500.0)"):
        assert want in text, (want, text)
