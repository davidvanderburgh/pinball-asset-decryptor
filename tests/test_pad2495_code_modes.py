"""PAD-2495: a mode's own code (``code = <name>``) on Spooky, Barrels of Fun, Pinball Brothers, American Pinball and Dutch
Pinball: the checks on it, and each runtime calling it (tools/jjp_emu/MODES.md, "A mode's own code on the other makers")."""
import importlib.util
import os
import re

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
MODES = os.path.join(ROOT, "tools", "spooky_emu", "modes")


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


T = _load("pad_t2039_standin", os.path.join(HERE, "test_pad2039_spooky_blocks.py"))
RM = T.RM


@pytest.fixture(scope="module")
def mk():
    return _load("pad_mkspkmodes_t2495", os.path.join(MODES, "mkspkmodes.py"))


# ============================================================================ Python: Spooky's P-ROC games, AP and DP
RUSH = '''
def idle(m, sw):
    if sw == "leftInlane" and m.can_start():
        m.start()


def start(m):
    m.my.n = 0
    m.words("GO")
    m.lamp("leftRampTriangle", 0x00ff40)
    m.log("started %d %s" % (7 / 2 * 10, m.running()))


def shot(m, sw):
    if sw == "rightInlane":
        m.my.n += 1
        m.score(7777777)
        m.add_seconds(30)
        m.log("hits %d left %d total %d" % (m.hits("rightInlane"), m.seconds_left(), m.total()))
        return True


def scored(m, sw):
    m.log("scored " + sw)


def tick(m):
    if m.my.n == 2:
        m.end()


def end(m, why):
    m.log("over: %s" % why)


def always(m):
    m.my.always = getattr(m.my, "always", 0) + 1


def ball(m, what):
    m.log("ball " + what)


def game_mode(m, name, started):
    m.log("game mode %s %s" % (name, started))
'''
THROWS = '''
def idle(m, sw):
    if sw == "leftOutlane":
        m.start()


def shot(m, sw):
    return m.nothing_like_it()
'''
LOOPS = '''
def idle(m, sw):
    if sw == "leftOutlane":
        while True:
            try:
                pass
            except Exception:
                pass
'''


@pytest.fixture
def rig(mk, tmp_path, monkeypatch):
    """play({file: text}) -> (runtime, game, hit(switch), wait(seconds), the log's text())."""
    def play(files, load_ok=True):
        port = mk.load_port(RM)
        src = tmp_path / "src"
        src.mkdir()
        for n, t in files.items():
            (src / n).write_text(t, encoding="utf-8")
        mk.stage(str(src), str(tmp_path / "pad"), port)
        logf = tmp_path / "padmodes.log"
        monkeypatch.setenv("PAD_MODES_LOG", str(logf))
        pm = _load("pad_padmodes_proc_t2495", str(tmp_path / "pad" / "padmodes_proc.py"))
        monkeypatch.setattr(pm, "panel_layer", lambda g, m, secs, scr=None: ("panel", m["title"], secs, scr))
        clock = [1000.0]
        real = pm.time.time
        base = real()
        game = T._Game(port)
        modes, title = pm.load_modes(game, str(tmp_path / "pad" / "modes"))
        # the game's clock is ours; it also runs, so a callback that never returns is seen to
        monkeypatch.setattr(pm.time, "time", lambda: clock[0] + (real() - base) * play.speed)
        r = pm._runtime_class(T._Mode)(game, modes, title)

        def wait(secs):
            end = clock[0] + secs
            while clock[0] < end:
                clock[0] += 0.05
                r.mode_tick()

        def hit(name):
            r.pad_switch(T._Sw(name))
            wait(0.3)
        r.evt_game_starting()
        r.evt_ball_starting()
        wait(1.0)
        return r, game, hit, wait, lambda: logf.read_text()
    play.speed = 0
    return play


FORM = "name = %s\nseconds = 20\nshots = rightInlane leftRampMake\npoints = 1000\ncode = %s\n"


def test_a_python_mode_plays_from_its_own_code(rig):
    r, game, hit, wait, log = rig({"1_rush.mode": FORM % ("Rush", "rush"), "rush.py": RUSH})
    m = r.pad_modes[0]
    hit("leftInlane")
    assert m["running"], log()
    assert "Rush says: started 35 True" in log()              # 7 / 2 is 3.5 on every Python
    assert game.LEDs.on.get("leftRampTriangle") == "00ff40"
    before = game.player.score
    hit("rightInlane")
    assert game.player.score == before + 7777777              # and not the form's 1,000 too
    assert re.search(r"Rush says: hits 1 left (49|50) total 7777777", log()), log()
    hit("leftRampMake")
    assert game.player.score == before + 7777777 + 1000 and "Rush says: scored leftRampMake" in log()
    game.modes.append(T.Skillshot())
    wait(1)
    assert "Rush says: game mode" in log()
    hit("rightInlane")
    assert not m["running"] and "Rush says: over: " in log()
    assert "leftRampTriangle" not in game.LEDs.on
    assert m["code_run"].api.my.always > 10
    game.trough.num_balls_in_play = 0
    wait(0.2)
    r.evt_ball_ending()
    said = re.findall(r"Rush says: ball (\w+)", log())
    assert said == ["game", "start", "drain", "end"], log()
    assert "failed" not in log()


def test_code_that_throws_is_logged_and_switched_off_and_the_form_goes_on(rig):
    r, game, hit, _wait, log = rig({"1_bad.mode": FORM % ("Bad", "bad"), "bad.py": THROWS})
    hit("leftOutlane")
    before = game.player.score
    for _ in range(7):
        hit("rightInlane")
    assert game.player.score == before + 7000                 # the form scored every one
    text = log()
    assert text.count("bad.py: shot() failed") == 5 and "line 8, in shot" in text and "nothing_like_it" in text
    assert "its code bad.py is switched off until the next power-up: it failed 5 times" in text


def test_code_that_never_returns_is_stopped(rig):
    rig.speed = 10
    r, _game, hit, _wait, log = rig({"1_loop.mode": FORM % ("Loop", "loop") + "start = leftInlane\n", "loop.py": LOOPS})
    hit("leftOutlane")
    assert "idle() did not return after 2 s (line" in log()
    hit("leftInlane")
    assert r.pad_modes[0]["running"]


def test_the_python_starter_plays(rig, mk):
    lg = mk.CM.LANGS["proc"]
    with open(lg.starter, encoding="utf-8") as f:
        src = f.read()
    r, game, hit, _wait, log = rig({"1_new.mode": FORM % ("New", "new") + "start = leftInlane\n", "new.py": src})
    hit("leftInlane")
    before = game.player.score
    hit("rightInlane")
    hit("rightInlane")
    assert game.player.score == before + 2 * (1000 + 1000) + 1000 and "failed" not in log(), log()


def test_the_check_reads_the_code(mk, tmp_path):
    port = mk.load_port(RM)

    def check(src, more="", files=()):
        for n in os.listdir(str(tmp_path)):
            os.remove(str(tmp_path / n))
        (tmp_path / "1_a.mode").write_text("name = A\nseconds = 5\ncode = a\n" + more)
        if src is not None:
            (tmp_path / "a.py").write_text(src, encoding="utf-8")
        for n in files:
            (tmp_path / n).write_bytes(b"x")
        return "\n".join(mk.check_modes(str(tmp_path), port)[1])
    assert check("def idle(m, sw):\n    m.start()\n") == ""
    assert "no start rule" in check("def shot(m, sw):\n    pass  # m.start()\n")
    assert "there is no a.py in the mode folder" in check(None, "start = leftInlane\n") 
    bad = check("def idle(m, sw):\n    if sw == 'nope':\n        m.start()\n    m.lamp('leftRampTriangle', 1)\n    m.lamp('noLamp', 1)\n"
                "    m.file_sound('gone.wav')\n    m.start_mode('9_none')\n")
    assert "nope is not a switch" in bad and "noLamp is not a lamp" in bad and "leftRampTriangle" not in bad
    assert "there is no gone.wav" in bad and "there is no 9_none.mode" in bad
    assert "a.py: line 2:" in check("def idle(m, sw):\n    m.start(\n")
    assert "line 2: the game's Python is 2.7" in check("def idle(m, sw):\n    m.log(f'{sw}')\n    m.start()\n")
    assert "it has blocks and code" in check("def idle(m, sw):\n    m.start()\n", files=("1_a.blocks.json",))


def test_the_build_carries_the_code_and_its_files(mk, tmp_path):
    (tmp_path / "1_a.mode").write_text("name = A\nseconds = 5\ncode = a\n")
    (tmp_path / "a.py").write_text("def idle(m, sw):\n    m.start()\n    m.file_sound('x.wav')\n    m.saved_put('best', 1)\n")
    (tmp_path / "x.wav").write_bytes(b"RIFF")
    files = {rel: src for rel, src, _m in mk.pad_files(str(tmp_path), mk.load_port(RM))}
    assert {"padcode_proc.py", "modes/a.py", "modes/x.wav", "modes/1_a.mode"} <= set(files)
    assert b"saved = 1" in files["modes/title.cfg"]


def test_the_python_runtime_is_python_2(mk):
    CM = mk.CM
    for f in ("padcode_proc.py", "template_mode.py", "padblocks_proc.py"):
        assert CM.syntax(os.path.join(MODES, "proc"), f[:-3], CM.LANGS["proc"]) is None, f
