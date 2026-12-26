"""PAD-2493: starts_on = select, ends_on and light_shots in the Godot runtime (Looney Tunes and Barrels of Fun), on a real
Godot with stand-ins for a Barrels of Fun game (test_pad2358_bof_godot.py). Skipped where there is no Godot."""
import os

import pytest

from tests import test_pad2130_spooky_godot as G
from tests import test_pad2358_bof_godot as B
from tests import test_pad2367_mix_godot as X

SWITCHES = """
    extends Node
    var on := {}
    var items := {22: {"name": "inlane_left"}, 18: {"name": "spinner"}, 30: {"name": "shooter_lane"}, 40: {"name": "left_btn"},
        41: {"name": "right_btn"}, 42: {"name": "action_btn"}, 43: {"name": "scoop"}, 44: {"name": "orbit"}, 45: {"name": "ramp"}}
    func is_active(n):
        return on.get(n, false)
"""
DRIVER = """
    extends Node
    var P = null
    func mode(n):
        for m in P.all:
            if m["name"] == n:
                return m
    func hit(n):
        Fast.sw_active.emit(n)
        Fast.sw_inactive.emit(n)
    func on():
        return P.all.filter(func(m): return m["running"]).map(func(m): return m["name"])
    func list():
        if P.blocks.menu == null:
            return "shut"
        var d = P.blocks.menu_of(P.blocks.menu)
        return "%s %s at %d" % [d["title"], d["items"], P.blocks.menu["sel"]]
    func ours(n):
        return Leds.items[n].commands.has(P.LED_PRI)
    func stop():
        for m in P.all:
            P._stop(m, "the test")
    func ball(shoot := false):
        Events.ball_ending.emit()
        Events.ball_ended.emit()
        Events.ball_started.emit(shoot)
    func _ready():
        P = get_node("/root/PadModes")
        Game.current_player = Game.new_player()
        Game.players = [Game.current_player, Game.new_player()]
        Game.gameplay_active = true
        Game.ball = 1
        Events.game_started.emit()
        Events.ball_started.emit(false)
        await get_tree().process_frame
        # ---- the list
        hit(22)
        print("STORY list %s running %s flippers %s" % [list(), on(), Flippers.flippers_enabled])
        hit(40)
        print("STORY left wraps: %s" % list())
        hit(41)
        hit(41)
        print("STORY right: %s" % list())
        hit(42)
        print("STORY picked %s, %s, hits %d %d" % [on(), list(), mode("Alpha")["hits"], mode("Beta")["hits"]])
        hit(22)
        print("STORY not over a running mode: %s" % list())
        stop()
        hit(22)
        P.blocks.menu["until"] = P.b_now() - 0.1
        await get_tree().process_frame
        await get_tree().process_frame
        print("STORY time out %s" % [on()])
        stop()
        Fast.sent = []
        hit(43)
        Coils.pulse(7)
        P.b_flippers()
        print("STORY scoop %s flippers %s kick %s" % [list(), Flippers.flippers_enabled, Fast.sent])
        hit(42)
        P.b_flippers()
        await get_tree().process_frame
        print("STORY scoop picked %s flippers %s kick %s" % [on(), Flippers.flippers_enabled, Fast.sent])
        stop()
        hit(22)
        Events.ball_ending.emit()
        print("STORY closed at the ball's end: %s %s" % [list(), on()])
        Events.ball_ended.emit()
        Events.ball_started.emit(false)
        # ---- the scoring shots
        hit(44)
        P._lamps_tick(mode("Carry"), P.b_now())
        print("STORY lamps own %s shots %s" % [mode("Carry")["lamp_sets"][0]["lamps"], mode("Carry")["lamp_sets"][1]["lamps"]])
        await get_tree().process_frame
        await get_tree().process_frame
        print("STORY lit %s %s %s" % [ours(1), ours(10), ours(11)])
        # ---- the ball ends, the mode does not
        hit(18)
        mode("Carry")["left"] = 20.0
        hit(45)
        print("STORY two run %s" % [on()])
        Events.ball_ending.emit()
        Events.ball_ended.emit()
        Game.timers_paused = true
        P._process(3.0)
        print("STORY between %s left %.1f lit %s %s" % [on(), mode("Carry")["left"], ours(1), ours(10)])
        Game.timers_paused = false
        Events.ball_started.emit(false)
        await get_tree().process_frame
        await get_tree().process_frame
        print("STORY resumed %s total %d lit %s shown %s" % [on(), mode("Carry")["total"], ours(10), P.shown["name"]])
        Events.ball_ending.emit()
        Events.ball_ended.emit()
        P._process(30.0)
        print("STORY clock ran out between balls %s" % [on()])
        Events.ball_started.emit(false)
        hit(44)
        Events.ball_ending.emit()
        Events.ball_ended.emit()
        Game.current_player_index = 1
        Events.ball_started.emit(false)
        print("STORY other player %s" % [on()])
        hit(44)
        Events.game_tilted.emit()
        print("STORY tilt %s" % [on()])
        Events.ball_ending.emit()
        Events.ball_ended.emit()
        Events.game_ended.emit()
        print("STORY game over %s" % [on()])
        # ---- a game event ends it
        Events.game_started.emit()
        Events.ball_started.emit(false)
        P._start(mode("Event"))
        P._event("ball_saved")
        var kept = on()
        P._event("multiball_end")
        print("STORY event %s then %s" % [kept, on()])
        print("STORY end")
        if "pad2358_t_" in OS.get_user_data_dir():
            OS.execute("rm", ["-rf", OS.get_user_data_dir()])
        get_tree().quit()
"""


def _mode(name, start, *lines):
    return "\n".join(("name = " + name, "start = " + start) + lines) + "\n"


PICK = ("starts_on = select", "select_buttons = left_btn right_btn action_btn", "select_hold = scoop", "seconds = 30")


@pytest.fixture(scope="module")
def story(tmp_path_factory):
    godot = G._godot()
    if godot is None:
        pytest.skip("no Godot 4 here")
    more = {
        "modes.gd": X.MODES, "switches.gd": SWITCHES, "coils.gd": X.COILS,
        "modes/title.cfg": "title = LABYRINTH\n",
        "modes/1.mode": _mode("Alpha", "inlane_left scoop", *PICK),
        "modes/2.mode": _mode("Beta", "inlane_left scoop", "select_title = PICK ONE", *PICK),
        "modes/3.mode": _mode("Carry", "orbit", "shots = spinner", "points = 500", "seconds = 40", "ends_on = clock",
                              "lamps = ORBIT_INNER SPEAKER_LEFT1", "lamp_color = #00ff00", "shot_lamps = SPEAKER_LEFT1 SPEAKER_RIGHT1",
                              "shot_lamp_color = #ff0000", "shot_lamp_pattern = solid"),
        "modes/4.mode": _mode("Plain", "ramp", "seconds = 40"),
        "modes/5.mode": _mode("Event", "", "start_on = extra_ball", "seconds = 40", "ends_on = event multiball_end",
                              ).replace("start = \n", ""),
    }
    root = str(tmp_path_factory.mktemp("pad2493"))
    with open(os.path.join(B.GODOT, "pad_blocks.gd"), encoding="utf-8") as f, \
            open(os.path.join(root, "pad_blocks.gd"), "w", encoding="utf-8", newline="\n") as g:
        g.write(f.read())
    _root, lines, out = B.run_story(godot, root, DRIVER, more)
    print("\n".join(lines))
    assert "end" in lines, out[-4000:]
    return "\n".join(lines)


@pytest.mark.parametrize("want", [
    'list PICK ONE ["Alpha", "Beta"] at 0 running [] flippers true',
    'left wraps: PICK ONE ["Alpha", "Beta"] at 1',
    'right: PICK ONE ["Alpha", "Beta"] at 1',
    'picked ["Beta"], shut, hits 0 0',
    'not over a running mode: shut',
    'time out ["Alpha"]',
    'scoop PICK ONE ["Alpha", "Beta"] at 0 flippers false kick []',
    'scoop picked ["Alpha"] flippers true kick ["pulse 7"]',
    'closed at the ball\'s end: shut []',
])
def test_the_list(story, want):
    assert want in story


@pytest.mark.parametrize("want", ["lamps own [1] shots [10, 11]", "lit true true true"])
def test_the_scoring_shots_are_lit(story, want):
    assert want in story


@pytest.mark.parametrize("want", [
    'two run ["Carry", "Plain"]',
    'between ["Carry"] left 17.0 lit false false',
    'resumed ["Carry"] total 500 lit true shown Carry',
    'clock ran out between balls []',
    'other player []',
    'tilt ["Carry"]',
    'game over []',
])
def test_a_mode_that_runs_on_after_its_ball(story, want):
    assert want in story


def test_a_game_event_ends_a_mode(story):
    assert 'event ["Event"] then []' in story
