"""PAD-2495: a mode's own code (``code = <name>``) on Spooky, Barrels of Fun, Pinball Brothers, American Pinball and Dutch
Pinball: the checks on it, and each runtime calling it (tools/jjp_emu/MODES.md, "A mode's own code on the other makers")."""
import importlib.util
import os
import re
import shutil
import sys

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
    return m.my.nothing_like_it()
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
        got = CM.syntax(os.path.join(MODES, "proc"), f[:-3], CM.LANGS["proc"])
        assert got is None or "there is no m." in got, f      # an m of the runtime's own is not a mode's


# ============================================================================ GDScript: Looney Tunes and Barrels of Fun
GD = os.path.join(MODES, "godot")
GD_RUSH = '''
var ticks := 0


func idle(m, sw):
    if sw == "leftInlane" and m.can_start():
        m.start()

func start(m):
    m.my.n = 0
    m.words("GO")
    m.lamp("leftRampTriangle", 0x00ff40)
    m.log("started %d %s %d %d" % [m.div(7, 2) * 10, m.running(), m.div(7, m.my.n), m.mod(7, m.my.n)])

func shot(m, sw):
    if sw == "rightInlane":
        m.my.n += 1
        m.score(7777777)
        m.add_seconds(30)
        m.log("hits %d left %d total %d" % [m.hits("rightInlane"), m.seconds_left(), m.total()])
        return true

func scored(m, sw):
    m.log("scored " + sw)

func tick(m):
    ticks += 1
    if m.my.n == 2:
        m.end()

func end(m, why):
    m.log("over: %s after %d" % [why, ticks])

func always(m):
    m.my.always = m.my.get("always", 0) + 1

func ball(m, what):
    m.log("ball %s" % what)

func game_mode(m, name, started):
    m.log("game mode %s %s %d" % [name, started, m.my.always])
'''
GD_START = "func idle(m, sw):\n    if sw == \"leftOutlane\":\n        m.start()\n\n"
godot = T.godot


@pytest.fixture
def gd(godot, tmp_path):
    """play({file: text}, switches...) -> what the stand-in game said."""
    (run, path), proj = godot
    n = [0]

    def play(files, *switches):
        n[0] += 1
        d = tmp_path / ("modes%d" % n[0])
        d.mkdir()
        for f, t in files.items():
            (d / f).write_text(t.replace("    ", "\t") if f.endswith(".gd") else t, encoding="utf-8", newline="\n")
        got = run(["--headless", "--path", path(str(proj)), "--script", path(os.path.join(GD, "BlocksStandIn.gd")), "--",
                   path(os.path.join(GD, "pad_blocks.gd")), path(str(d)), "ACME"] + list(switches))
        return got.stdout + got.stderr
    return play


def test_a_gdscript_mode_plays_from_its_own_code(gd):
    said = gd({"1_rush.mode": FORM % ("Rush", "rush"), "rush.gd": GD_RUSH},
              "leftInlane", "wait:1", "rightInlane", "leftRampMake", "wait:0.3", "rightInlane", "wait:0.3")
    assert "Rush: started by its code" in said, said
    assert "Rush says: started 30 true 0 0" in said, said
    assert re.search(r"Rush says: hits 1 left 4\d total 7777777", said), said
    assert said.count("Rush: shot ") == 1 and "Rush says: scored leftRampMake" in said, said     # its code took the others
    assert re.search(r"Rush says: game mode ACME true \d", said), said
    assert re.search(r"Rush says: over: its code after \d+", said), said
    assert "Rush: ended (its code), 1 shot(s), total 15556554" in said, said
    assert re.findall(r"Rush says: ball (\w+)", said)[:2] == ["game", "start"], said
    assert "SCRIPT ERROR" not in said and "Parse Error" not in said, said


def test_gdscript_that_goes_wrong_is_switched_off_and_the_form_goes_on(gd):
    said = gd({"1_bad.mode": FORM % ("Bad", "bad"), "bad.gd": GD_START + "func shot(m, sw):\n    m.lamp(\"noLamp\", 1)\n",
               "2_slow.mode": FORM % ("Slow", "slow"),
               "slow.gd": GD_START + "func start(m):\n    var t = Time.get_ticks_msec()\n    while Time.get_ticks_msec() - t < 2300:\n        pass\n",
               "3_torn.mode": FORM % ("Torn", "torn"), "torn.gd": "func shot(m, sw\n"},
              "leftOutlane", *["rightInlane"] * 7)
    assert "Bad: its code bad.gd is switched off until the next power-up: 5 calls of it were wrong" in said, said
    assert said.count("noLamp") == 5 and said.count("Bad: shot ") == 7, said
    assert re.search(r"Slow: its code slow.gd is switched off until the next power-up: idle\(\) took 2\d\d\d ms", said), said
    assert "Torn: FAIL - its code torn.gd does not play: Godot cannot read it" in said, said


def test_gdscript_that_never_returns_ends_the_game_once(gd):
    import uuid
    files = {"1_loop.mode": FORM % ("Loop", "loop"),
             "loop.gd": "# %s\nfunc idle(m, sw):\n    while true:\n        pass\n" % uuid.uuid4()}
    first = gd(files, "leftOutlane", "view", "rightInlane")
    assert "Loop: started" not in first and "Loop: ended" not in first
    again = gd(files, "leftOutlane")
    assert "Loop: FAIL - its code loop.gd does not play: one of its functions never returned" in again, again


@pytest.mark.parametrize("code,why", [
    ("func shot(m, sw):\n    m.score(5 / hits)", "line 2: a 0 in hits would stop the whole game. Write m.div(a, hits)"),
    ("func tick(m):\n    x %= n", "line 2: a 0 in n would stop the whole game. Write m.mod(a, n)"),
    ("func tick(m):\n    m.score(5 / 0)", "line 2: a 0 in 0 would"),
    ("func shot(m, sw):\n    m.scroe(5)", "line 2: there is no m.scroe()"),
    ("func shot(m, sw)\n    m.score(5)", "line 1: there is no : after the func"),
    ("func shot(m, sw):\n    if sw == \"a:b\"\n        pass", "line 2: there is no : after the if"),
    ("func shot(m, sw):\n    m.score((5)", "line 2: a ( is never closed"),
    ("func shot(m, sw):\n    m.hud(\"a)", "line 2: a text is not closed"),
    ("func tick(m, a, b):\n    pass", "line 1: tick() is handed 1 value, not 3"),
    ("func tick(m):\n    pass\n  pass", "line 3: starts with spaces, and the lines above it with tabs"),
    ("func tick(m):\n    m.score(5 / 2 + 7 % 3 / 2.5 / float(x))\n    m.hud(\"%d / %d\" % [1, 2]) # a / b", None),
    ("var x := {\n    a = 1,\n}\nfunc tick(m):\n    var a: int = 5 if x else 3\n    if a: pass", None)])
def test_the_check_reads_gdscript(mk, tmp_path, code, why):
    CM = mk.codemodes if hasattr(mk, "codemodes") else _load("pad_codemodes_t2495", os.path.join(MODES, "codemodes.py"))
    (tmp_path / "a.gd").write_text(code.replace("    ", "\t"), encoding="utf-8")
    got = CM.syntax(str(tmp_path), "a", CM.LANGS["godot"])
    assert got is None if why is None else got.startswith(why), got


def test_every_language_has_the_same_calls_and_functions():
    CM = _load("pad_codemodes_t2495", os.path.join(MODES, "codemodes.py"))
    want = CM.calls(CM.LANGS["proc"])
    assert len(want) > 40
    for lg in CM.LANGS.values():
        assert CM.calls(lg) - {"text"} == want, lg.key      # C has text(): the others have their own way to write a number
        assert CM.syntax(os.path.dirname(lg.starter), os.path.splitext(os.path.basename(lg.starter))[0], lg) is None


def test_the_guide_lists_every_call_and_its_examples_pass_check(tmp_path):
    CM = _load("pad_codemodes_t2495", os.path.join(MODES, "codemodes.py"))
    with open(os.path.join(ROOT, "tools", "jjp_emu", "MODES.md"), encoding="utf-8") as f:
        part = f.read().split("## A mode's own code on the other makers (PAD-2495)")[1].split("\n## ")[0]
    table = part.split("### What the code calls")[1].split("### Python")[0]
    assert CM.calls(CM.LANGS["proc"]) - set(re.findall(r"`(\w+)\(", table)) == set()
    for key, fence in (("proc", "python"), ("godot", "gdscript"), ("freewpc", "c"), ("unity", "csharp")):
        lg = CM.LANGS[key]
        src = re.search(r"```%s\n(.*?)```" % fence, part, re.S).group(1)
        (tmp_path / ("a" + lg.ext)).write_text(src, encoding="utf-8")
        assert CM.syntax(str(tmp_path), "a", lg) is None, key
        assert re.search(r"\bm\s*(?:\.|->)\s*score\(", src)
        if lg.built and sys.platform.startswith("linux") and shutil.which(CM._TOOLS[key][0]):
            (tmp_path / "a.mode").write_text("name = A\ncode = a\n", encoding="utf-8")
            assert CM.build(str(tmp_path), lg, True) == 0, key


def test_a_godot_build_carries_the_code(mk, tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    (src / "1_a.mode").write_text("name = A\nseconds = 20\npoints = 5000\ncode = a\n", encoding="utf-8")
    (src / "a.gd").write_text("func idle(m, sw):\n\tm.start()\n", encoding="utf-8")
    mk.stage(str(src), str(tmp_path / "pad"), mk.load_port("legends_of_tera-2025.10.08"))
    got = {os.path.relpath(os.path.join(d, f), tmp_path / "pad").replace(os.sep, "/")
           for d, _, fs in os.walk(tmp_path / "pad") for f in fs}
    assert {"pad_modes.gd", "pad_blocks.gd", "pad_code.gd", "modes/a.gd"} <= got, got


@pytest.mark.skipif(not sys.platform.startswith("linux") or not shutil.which("gcc"), reason="needs Linux gcc")
def test_c_code_is_built_and_a_mistake_names_its_line(tmp_path, capsys):
    CM = _load("pad_codemodes_t2495", os.path.join(MODES, "codemodes.py"))
    lg = CM.LANGS["freewpc"]
    for n in ("good", "bad"):
        (tmp_path / ("1_%s.mode" % n)).write_text("name = %s\ncode = %s\n" % (n, n), encoding="utf-8")
        shutil.copyfile(lg.starter, str(tmp_path / (n + ".c")))
    assert CM.build(str(tmp_path), lg) == 0
    with open(str(tmp_path / "bad.c"), "a", encoding="utf-8") as f:
        f.write("void always(pad_mode *m) { m->scroe(5); }\n")
    line = open(str(tmp_path / "bad.c"), encoding="utf-8").read().count("\n")
    capsys.readouterr()
    assert CM.build(str(tmp_path), lg, True) == 1
    said = capsys.readouterr().out
    assert "good.c: built" in said and "bad.c: not built" in said and "bad.c:%d:" % line in said, said
    assert (tmp_path / "good.so").is_file() and not (tmp_path / "bad.so").exists()
    assert not CM.stale(str(tmp_path), "good", lg) and CM.build(str(tmp_path), lg) == 1      # only the bad one again
    assert "good.c" not in capsys.readouterr().out


# ============================================================================ C#: Spooky's Unity games
CS = "using System;\nusing PadModes;\npublic class Mode : ModeCode {\n    int z; string s;\n%s\n}\n"
CS_MODES = {
    "rush": """    public override void idle(ModeApi m, string sw) { if (sw == "go" && m.can_start()) m.start(); }
    public override void start(ModeApi m) { z = 0; m.log("started " + m.seconds_left() + " div " + m.div(7, 0)); }
    public override bool shot(ModeApi m, string sw) { z++; m.score(500 * z); m.log("hit " + z + " total " + m.total()); if (z == 3) m.end(); return z == 2; }
    public override void scored(ModeApi m, string sw) { m.log("scored " + sw); }
    public override void end(ModeApi m, string why) { m.log("over with " + m.total()); }""",
    "crash": """    public override void always(ModeApi m) { m.log("" + s.Length); }""",
    "loop": """    public override void idle(ModeApi m, string sw) { if (sw == "spin") while (true) { try { z++; } catch (Exception) { } } }""",
    "deep": """    int f(int a) { return f(a + 1) + 1; }
    public override void idle(ModeApi m, string sw) { if (sw == "deep") m.log("" + f(1)); }"""}


@pytest.mark.skipif(not sys.platform.startswith("linux") or not shutil.which("mcs") or not shutil.which("mono"),
                    reason="needs Linux mcs and mono")
def test_csharp_modes_are_built_and_play_from_their_own_code(tmp_path, capsys):
    import subprocess
    CM = _load("pad_codemodes_t2495", os.path.join(MODES, "codemodes.py"))
    lg, u, d = CM.LANGS["unity"], os.path.join(MODES, "unity"), tmp_path / "modes"
    d.mkdir()
    for n, body in CS_MODES.items():
        (d / (n + ".mode")).write_text("name = %s\nseconds = 20\npoints = 100\nshots = ramp\ncode = %s\n" % (n.title(), n), encoding="utf-8")
        (d / (n + ".cs")).write_text(CS % body, encoding="utf-8")
    assert CM.build(str(d), lg) == 0, capsys.readouterr().out
    exe = str(tmp_path / "PadModes.exe")            # as on the game: the runtime is the assembly PadModes
    subprocess.run(["mcs", "-nologo", "-out:" + exe] + [os.path.join(u, n) for n in ("PadBlocks.cs", "PadCode.cs", "BlocksStandIn.cs")],
                   check=True, stdout=subprocess.DEVNULL)
    got = subprocess.run(["mono", exe, str(d), "Game Mode", "go", "ramp", "ramp", "ramp", "wait:1", "spin", "deep", "go", "ramp"],
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True, timeout=120)
    said = got.stdout
    assert got.returncode == 0, said
    assert "Rush says: started 20 div 0" in said and "Rush says: over with 3100" in said, said     # 500+100, 1000, 1500
    assert said.count("Rush says: scored ramp") == 2 and "Rush says: hit 2 total 1600" in said, said
    assert said.count("Crash: crash.cs: always() failed: NullReferenceException") == 5, said
    assert "Crash: its code crash.cs is switched off until the next power-up: it failed 5 times" in said, said
    assert "Loop: its code loop.cs is switched off until the next power-up: idle() did not return after 2 s" in said, said
    assert "Deep: deep.cs: idle() failed: StackOverflowException" in said, said
    assert said.count("Rush says: started") == 2 and said.count("Rush says: hit 1 ") == 2, said    # the game went on

    with open(str(d / "rush.cs"), "a", encoding="utf-8") as f:
        f.write("class More { void f(ModeApi m) { m.scroe(5); } }\n")
    line = (d / "rush.cs").read_text(encoding="utf-8").count("\n")
    assert CM.build(str(d), lg, True) == 1
    out = capsys.readouterr().out
    assert "rush.cs: not built" in out and "rush.cs(%d," % line in out and "crash.cs: built" in out, out
    assert (d / "crash.dll").is_file() and not (d / "rush.dll").exists()


def test_the_unity_check_reads_csharp_and_the_build_carries_it(mk, tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    (src / "1_a.mode").write_text("name = A\nseconds = 20\npoints = 5000\ncode = a\n", encoding="utf-8")
    (src / "a.cs").write_text(CS % "    public override void idle(ModeApi m, string sw) { m.start(); }", encoding="utf-8")
    (src / "a.dll").write_bytes(b"MZ")
    mk.stage(str(src), str(tmp_path / "pad"), mk.load_port("scooby_doo-2025.12.01.09"))
    assert (tmp_path / "pad" / "modes" / "a.dll").read_bytes() == b"MZ"
    CM = _load("pad_codemodes_t2495", os.path.join(MODES, "codemodes.py"))
    (src / "a.cs").write_text(CS % "    // m.nope()\n    void f(ModeApi m) { m.hud(\"m.nope()\"); m.scroe(5); }", encoding="utf-8")
    assert CM.syntax(str(src), "a", CM.LANGS["unity"]).endswith("there is no m.scroe()")
