"""PAD-2130: handicap and difficulty on Spooky's Godot runtime (godot/pad_modes.gd, Looney Tunes): the same
arithmetic as JJP's (mkjjpmodes.level_scale) and P-ROC's (padmodes_proc.py), each start scaled for the player
up, and the operator's page (both flipper buttons held 5 s in attract) that changes the levels and keeps them
in user://pad_settings.cfg.

The source checks run everywhere.  The story runs the real pad_modes.gd on Godot 4 headless (PAD_GODOT or godot
on PATH; on Windows a /opt/Godot_v4* in WSL Ubuntu, as test_pad2039_spooky_blocks.py finds it), with stand-ins
for the game's autoloads (Game, Warden, Switches, ...), twice over one user:// folder: the second run reads what
the first one's page saved.
"""
import importlib.util
import os
import re
import shutil
import subprocess
import sys
import textwrap
import uuid

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GD = os.path.join(ROOT, "tools", "spooky_emu", "modes", "godot", "pad_modes.gd")
PROC = os.path.join(ROOT, "tools", "spooky_emu", "modes", "proc", "padmodes_proc.py")
LOONEY = os.path.join(ROOT, "tools", "spooky_emu", "modes", "ports", "legends_of_tera-2025.10.08.json")


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def mj():
    return _load("pad_mkjjpmodes_t2130g", os.path.join(ROOT, "tools", "jjp_emu", "mkjjpmodes.py"))


@pytest.fixture(scope="module")
def src():
    with open(GD, encoding="utf-8") as f:
        return f.read()


def _gd_list(src, name):
    m = re.search(r"^const %s := \[([^\]]*)\]" % name, src, re.M)
    assert m, name
    return [int(x) if re.match(r"^-?\d+$", x.strip()) else x.strip().strip('"') for x in m.group(1).split(",")]


def _gd_const(src, name):
    m = re.search(r"^const %s := (.+?)\s*(#.*)?$" % name, src, re.M)
    assert m, name
    return m.group(1).strip().strip('"')


# ------------------------------------------------------------------ the source
def test_the_tables_are_jjps(src, mj):
    assert _gd_list(src, "HC_TIME") == list(mj.HANDICAP_TIME)
    assert _gd_list(src, "DF_TIME") == list(mj.DIFFICULTY_TIME)
    assert _gd_list(src, "DF_KEYS") == list(mj.DIFFICULTY_KEYS)
    assert _gd_list(src, "DF_NAMES") == list(mj.DIFFICULTY_NAMES)
    assert int(_gd_const(src, "DF_MEDIUM")) == mj.DIFFICULTY_MEDIUM
    assert int(_gd_const(src, "HC_PLAYERS")) == mj.HANDICAP_PLAYERS
    assert float(_gd_const(src, "PAGE_HOLD")) == 5.0 and float(_gd_const(src, "PAGE_IDLE")) == 20.0
    assert _gd_const(src, "SETTINGS_FILE") == "user://pad_settings.cfg"


def test_the_formula_is_jjps(src):
    body = src[src.index("static func level_scale("):]
    body = body[:body.index("\n\n\n")]
    assert "if n <= 0:\n\t\treturn n" in body
    assert "th = 200 - th" in body and "td = 200 - td" in body
    assert "return maxi(1, (n * th * td + 5000) / 10000)" in body


def test_the_log_lines_are_proc_s(src):
    with open(PROC, encoding="utf-8") as f:
        proc = f.read()
    line = ('"%s": player %d handicap %+d, difficulty %s: %d s (%d), shots to finish %d (%d), starts %d (%d), '
            'ball save %d s (%d), multiball save %d s (%d)')
    assert line in src and line in proc.replace("'\n                '", "")
    for s in ("settings page ready: hold %s and %s for %d s in attract", "settings page: OPEN",
              "settings page: %s = %s", "settings page: CLOSED (%s), %s: handicap %s, difficulty %s",
              "handicap %s, difficulty %s (title.cfg, then %s)",
              '"%s  (%d of %d)"'):
        assert s in src, s
        assert s.strip('"') in proc, s
    assert '"LEFT: NEXT   RIGHT: CHANGE   BOTH: SAVE"' in src     # one hint line inside the box


def test_every_start_is_scaled_from_the_base(src):
    assert 'm["base"] = {"seconds": m["seconds"], "complete": m["complete"], "ball_save": m["ball_save"],' in src
    assert 'm["hc_off"] = str(cfg.get("use_handicap", "yes"))' in src
    start = src[src.index("func _start(m: Dictionary)"):]
    start = start[:start.index("\n\n\n")]
    assert start.index("_levels(m)") < start.index('m["left"] = float(m["seconds"])')
    assert src.count("_need(m)") >= 3 and 'm["hits"] >= m["start_count"]' not in src
    assert "load_levels(title)" in src and "page_setup()" in src


def test_the_looney_tunes_flipper_buttons_are_in_its_port():
    import json
    with open(LOONEY, encoding="utf-8") as f:
        port = json.load(f)
    assert {"flipper_button_ll", "flipper_button_lr"} <= set(port["switches"])


# ------------------------------------------------------------------ the story, on Godot
def _godot():
    """(run(bash env prefix, args) -> CompletedProcess, path(windows path) -> its path there), or None."""
    if sys.platform != "win32":
        exe = os.environ.get("PAD_GODOT") or shutil.which("godot") or shutil.which("godot4")
        if not exe:
            import glob
            found = sorted(glob.glob("/opt/Godot_v4*_linux.x86_64"))
            exe = found[-1] if found else None
        if not exe:
            return None
        return (lambda env, args: subprocess.run([exe] + args, capture_output=True, text=True, timeout=300,
                                                 env=dict(os.environ, GODOT_SILENCE_ROOT_WARNING="1", **env)),
                lambda p: p)
    if not shutil.which("wsl"):
        return None

    def path(p):
        p = os.path.abspath(p).replace("\\", "/")
        return "/mnt/%s%s" % (p[0].lower(), p[2:])

    def wsl(line):
        return subprocess.run(["wsl", "-d", "Ubuntu", "-u", "root", "--", "bash", "-c", line], capture_output=True,
                              text=True, timeout=300, env=dict(os.environ, MSYS_NO_PATHCONV="1"))
    try:
        got = wsl("ls /opt/Godot_v4*_linux.x86_64 2>/dev/null | sort | tail -1")
    except Exception:
        return None
    exe = got.stdout.strip()
    if got.returncode != 0 or not exe:
        return None
    return (lambda env, args: wsl("GODOT_SILENCE_ROOT_WARNING=1 %s '%s' %s" % (
        " ".join("%s='%s'" % kv for kv in env.items()), exe, " ".join("'%s'" % a for a in args))), path)


def _gd(text):
    return textwrap.dedent(text).lstrip("\n").replace("    ", "\t")


STUBS = {
    "game.gd": """
        extends Node
        signal game_started
        signal ball_started(shoot_again)
        signal ball_ending
        signal ball_ended
        signal game_ended
        signal tilt_warning(tilted, times)
        signal quick_clip(c, how)
        class P:
            var data := {"score": 0, "extra_balls_pending": 0, "extra_balls_earned": 0}
        var ball := 0
        var balls_per_game := 3
        var current_player = null
        var current_player_index := 0
        var game_title := "LOONEY TUNES"
        var gameplay_active := false
        var multiplier := 1
        var players := []
        var tilted := false
        var timers_paused := false
        var version := "2025.10.08"
        func new_player():
            return P.new()
        func score(points):
            current_player.data.score += points
            return points
    """,
    "warden.gd": """
        extends Node
        signal sw_active(sw)
        signal sw_inactive(sw)
        const OPCODE_SET_LED := 1
        const TX := 2
        var sw_test_active := false
        var switch_states := []
        var outbound_message_queue := []
    """,
    "switches.gd": """
        extends Node
        var items := {22: {"name": "inlane_left"}, 18: {"name": "spinner"}, 21: {"name": "flipper_eos_ll"},
            13: {"name": "flipper_eos_lr"}, 83: {"name": "flipper_button_ul"}, 82: {"name": "flipper_button_ur"},
            86: {"name": "flipper_button_ll"}, 80: {"name": "flipper_button_lr"}}
    """,
    "modes.gd": """
        extends Node
        var all_modes := {}
        var modes := []
        var pad_place = null
        var changed = null
        func access(_n):
            return null
        func add(_n):
            pass
    """,
    "audio.gd": """
        extends Node
        var active_voice_key = null
        var music_player = null
        var voice_player = null
        var sfx := {}
        var voice_lines := {}
        func play_sfx(_n):
            pass
        func play_voice(_n, _how):
            pass
    """,
    "flippers.gd": """
        extends Node
        var flippers_enabled := true
        func disable():
            flippers_enabled = false
            print("STUB flippers off")
        func enable():
            flippers_enabled = true
            print("STUB flippers on")
    """,
    "leds.gd": """
        extends Node
        const ORBIT_INNER := 1
        func enable(_n, _p, _o, _rgb, _a, _b):
            pass
        func disable(_n, _p, _b):
            pass
    """,
    "coils.gd": """
        extends Node
        const SHAKER := 1
        const VUK := 2
        var items := {}
        func pulse(_c):
            pass
        func pulse_ms(_c, _ms):
            pass
        func dangerous_hold(_c, _pct):
            pass
        func release_hold(_c):
            pass
    """,
    "game_mode.gd": """
        extends Node
        const PLAY_QUEUED := 1
    """,
}

# The story: the game's moments as the stand-ins' signals, the page's clock moved on by hand
DRIVER = """
    extends Node
    var P = null
    func press(n):
        Warden.sw_active.emit(n)
    func release(n):
        Warden.sw_inactive.emit(n)
    func tap(n):
        press(n)
        release(n)
    func hold_open():
        press(86)
        press(80)
        P.page_tick()
        P.page_held_at -= 6.0
        P.page_tick()
        release(80)
        release(86)
    func ball(player):
        Game.current_player_index = player
        Game.ball += 1
        Game.ball_started.emit(false)
    func _ready():
        P = get_node("/root/PadModes")
        var run: String = OS.get_cmdline_user_args()[0]
        print("STORY user dir %s" % OS.get_user_data_dir())
        Game.current_player = Game.new_player()
        Game.players = [Game.current_player, Game.new_player()]
        Game.gameplay_active = true
        Game.game_started.emit()
        ball(0)
        if run == "first":
            press(86)      # in a game the page never opens
            press(80)
            P.page_tick()
            P.page_held_at -= 6.0
            P.page_tick()
            release(80)
            release(86)
            print("STORY in game, open %s" % P.page_open)
        for i in 5:
            tap(18)
        Game.ball_ending.emit()
        ball(1)
        for i in 5:
            tap(18)
        tap(22)
        Game.ball_ending.emit()
        Game.gameplay_active = false
        Game.current_player = null
        Game.game_ended.emit()
        if run == "first":
            hold_open()
            tap(80)                    # Player 1: -2 -> -1
            tap(86)
            tap(80)                    # Player 2: +1 -> +2 -> +3 -> -3
            tap(80)
            tap(80)
            tap(86)
            tap(86)
            tap(86)                    # Custom Mode Difficulty
            print("STORY page shows %s / %s" % [P.labels["title"].text, P.labels["value"].text])
            tap(80)                    # Hard -> Extra Hard -> Very Easy
            tap(80)
            press(86)
            press(80)
            release(80)
            release(86)
            print("STORY saved %s" % FileAccess.get_file_as_string("user://pad_settings.cfg").replace("\\n", "|"))
            hold_open()
            P.page_last -= 21.0
            P.page_tick()
        else:
            if "pad2130_t_" in OS.get_user_data_dir():
                OS.execute("rm", ["-rf", OS.get_user_data_dir()])
        print("STORY END open %s" % P.page_open)
        get_tree().quit()
"""

TITLE = "handicap = -2 1\ndifficulty = hard\n"
MODES = {
    "1_carrot.mode": "name = Carrot\nstart = spinner\nstart_count = 3\nseconds = 30\ncomplete = 10\n"
                     "ball_save = 8\nmultiball = 0 15\n",
    "2_plain.mode": "name = Plain\nstart = inlane_left\nseconds = 25\ncomplete = 4\nuse_handicap = no\n",
}


@pytest.fixture(scope="module")
def godot():
    g = _godot()
    if g is None:
        pytest.skip("no Godot 4 here (Linux: PAD_GODOT or godot on PATH; Windows: /opt/Godot_v4* in WSL Ubuntu)")
    return g


def _project(root, user_dir):
    os.makedirs(os.path.join(root, "stubs"))
    os.makedirs(os.path.join(root, "pad", "modes"))
    os.makedirs(os.path.join(root, "assets", "fonts"))
    for fn, text in STUBS.items():
        with open(os.path.join(root, "stubs", fn), "w", encoding="utf-8", newline="\n") as f:
            f.write(_gd(text))
    with open(os.path.join(root, "driver.gd"), "w", encoding="utf-8", newline="\n") as f:
        f.write(_gd(DRIVER))
    shutil.copy(GD, os.path.join(root, "pad", "pad_modes.gd"))
    d = os.path.join(root, "pad", "modes")
    for fn, text in dict(MODES, **{"title.cfg": TITLE, "no_input_trace": ""}).items():
        with open(os.path.join(d, fn), "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
    auto = [("Game", "stubs/game.gd"), ("Warden", "stubs/warden.gd"), ("Switches", "stubs/switches.gd"),
            ("Modes", "stubs/modes.gd"), ("Audio", "stubs/audio.gd"), ("Flippers", "stubs/flippers.gd"),
            ("Leds", "stubs/leds.gd"), ("Coils", "stubs/coils.gd"), ("GameMode", "stubs/game_mode.gd"),
            ("PadModes", "pad/pad_modes.gd"), ("Driver", "driver.gd")]
    with open(os.path.join(root, "main.tscn"), "w", encoding="utf-8", newline="\n") as f:
        f.write('[gd_scene format=3]\n\n[node name="Main" type="Node"]\n')
    with open(os.path.join(root, "project.godot"), "w", encoding="utf-8", newline="\n") as f:
        f.write('config_version=5\n\n[application]\n\nconfig/name="pad2130"\nrun/main_scene="res://main.tscn"\nconfig/use_custom_user_dir=true\n'
                'config/custom_user_dir_name="%s"\n\n[autoload]\n\n%s\n' % (
                    user_dir, "".join('%s="*res://%s"\n' % a for a in auto)))


def _story(godot, root, which):
    run, path = godot
    got = run({"PAD_MODES_LOG": "/dev/null"}, ["--headless", "--quit-after", "300", "--path", path(root), "--", which])
    out = got.stdout + got.stderr
    assert got.returncode == 0, out
    assert "SCRIPT ERROR" not in out and "Parse Error" not in out and "Compile Error" not in out, out
    return [ln.split(" ", 2)[-1] if ln.startswith("PADMODES: ") else ln for ln in got.stdout.splitlines()]


def test_the_godot_runtime_plays_handicap_and_the_page(godot, tmp_path, mj):
    user_dir = "pad2130_t_%s" % uuid.uuid4().hex[:10]
    root = str(tmp_path / "proj")
    _project(root, user_dir)
    sc = mj.level_scale

    first = _story(godot, root, "first")
    text = "\n".join(first)
    assert "handicap -2 +1 +0 +0, difficulty Hard (title.cfg, then nothing saved)" in text
    assert "settings page ready: hold flipper_button_ll and flipper_button_lr for 5 s in attract" in text
    assert "STORY in game, open false" in text
    # player 1 (-2, Hard): the start count, then every value scaled from the mode as written
    need1 = sc(3, -2, 3, True)
    assert need1 == 4 and "Carrot: start switch spinner hit (%d of %d)" % (need1, need1) in text
    assert ('"Carrot": player 1 handicap -2, difficulty Hard: %d s (30), shots to finish %d (10), starts %d (3), '
            'ball save %d s (8), multiball save %d s (15)' % (sc(30, -2, 3), sc(10, -2, 3, True), need1,
                                                               sc(8, -2, 3), sc(15, -2, 3))) in text
    # player 2 (+1, Hard): from the base again, never compounded
    need2 = sc(3, 1, 3, True)
    assert "Carrot: start switch spinner hit (%d of %d)" % (need2, need2) in text
    assert ('"Carrot": player 2 handicap +1, difficulty Hard: %d s (30), shots to finish %d (10), starts %d (3), '
            'ball save %d s (8), multiball save %d s (15)' % (sc(30, 1, 3), sc(10, 1, 3, True), need2,
                                                               sc(8, 1, 3), sc(15, 1, 3))) in text
    assert '"Plain": player' not in text and "Plain: STARTED (25 s)" in text      # use_handicap = no
    # the page
    lines = [ln for ln in first if ln.startswith("settings page") or ln.startswith("STORY") or ln.startswith("STUB")]
    i = lines.index("settings page: OPEN")
    assert lines[i - 1] == "STUB flippers off"
    assert lines[i + 1:i + 9] == [
        "settings page: Player 1 Handicap = -1",
        "settings page: Player 2 Handicap = +2",
        "settings page: Player 2 Handicap = +3",
        "settings page: Player 2 Handicap = -3",
        "STORY page shows CUSTOM MODE DIFFICULTY  (5 of 5) / Hard",
        "settings page: Custom Mode Difficulty = Extra Hard",
        "settings page: Custom Mode Difficulty = Very Easy",
        lines[i + 8]]
    assert re.match(r"settings page: CLOSED \(both flippers\), saved to .*/%s/pad_settings\.cfg: "
                    r"handicap -1 -3 \+0 \+0, difficulty Very Easy$" % user_dir, lines[i + 8]), lines[i + 8]
    assert lines[i + 9] == "STUB flippers on"
    assert lines[i + 10] == ("STORY saved # PAD custom mode settings, changed on the machine (PAD-2130)|"
                             "hcap1 = -1|hcap2 = -3|hcap3 = 0|hcap4 = 0|difficulty = very_easy|")
    assert any(re.match(r"settings page: CLOSED \(20 s with no press\), saved to ", ln) for ln in lines[i + 11:])
    assert lines[-1] == "STORY END open false"

    # the second run: what the page saved wins over title.cfg
    second = "\n".join(_story(godot, root, "second"))
    assert re.search(r"handicap -1 -3 \+0 \+0, difficulty Very Easy \(title\.cfg, then .*/%s/pad_settings\.cfg\)"
                     % user_dir, second), second
    need1 = sc(3, -1, 0, True)
    assert ('"Carrot": player 1 handicap -1, difficulty Very Easy: %d s (30), shots to finish %d (10), starts %d '
            '(3), ball save %d s (8), multiball save %d s (15)' % (sc(30, -1, 0), sc(10, -1, 0, True), need1,
                                                                    sc(8, -1, 0), sc(15, -1, 0))) in second
    assert "settings page: OPEN" not in second
