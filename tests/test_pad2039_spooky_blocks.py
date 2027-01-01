"""PAD-2039: modes made of blocks on Spooky games. The compiler (tools/spooky_emu/modes/spkblocks.py), the check and
the build (mkspkmodes.py), the app's new/duplicate/delete, the editor's strings, and the P-ROC runtime's interpreter
(padblocks_proc.py inside padmodes_proc.py) playing the emulator proof's two modes (proof_spkblocks.py) on a stand-in
game; the Unity runtime's (PadBlocks.cs) playing them on its stand-in (BlocksStandIn.cs) on mono, and the Godot runtime's
(pad_blocks.gd in pad_modes.gd, Looney Tunes) on its stand-in (godot/BlocksStandIn.gd) on Godot. The same modes
are proven on the rig with rigrun.sh (docs/plans/spooky_modes.md, PAD-2039).
"""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import types

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MODES = os.path.join(ROOT, "tools", "spooky_emu", "modes")
RM = "rick_and_morty-2022.09.02"
AC = "alice_cooper-1.1.0.5"


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def mk():
    return _load("pad_mkspkmodes_t2039", os.path.join(MODES, "mkspkmodes.py"))


@pytest.fixture(scope="module")
def proof():
    return _load("pad_proof_spkblocks_t2039", os.path.join(MODES, "proc", "proof_spkblocks.py"))


def _read(*p):
    with open(os.path.join(ROOT, *p), encoding="utf-8") as f:
        return f.read()


# ============================================================================ the compiler
UNITY = ("scooby_doo-2025.12.01.09", "beetlejuice-2026.09.15.11", "evil_dead-2026.07.15", "halloween_78-1.18.1",
         "ultraman-1.18", "texas_chainsaw-1.00")
LOONEY = ("legends_of_tera-2025.10.08", "legends_of_tera-2025.03.01")
PINHECK = ("jetsons-V004", "dominos-V006", "rob_zombie-V026")


def test_the_proc_unity_and_godot_games_play_blocks_and_the_others_do_not_yet(mk):
    S = mk.spk()
    for label in (RM, AC) + UNITY + LOONEY:
        port = mk.load_port(label)
        assert S.plays_blocks(port)
        cat = S.catalogue(port)
        assert "combo" in cat["hats"] and "light_show" in cat["ops"]
        # Evil Dead's game keeps no running state for its own modes: no "a game mode runs" / played blocks there
        gm = port.get("framework") != "evil_dead"
        assert ("stock" in cat["conds"]) == gm and ("played" in cat["hats"]) == gm, label
        more = {"menu_open", "menu_close", "flippers", "hud_gauge", "clip", "game_show", "online_add"}      # PAD-2369
        assert set(cat["ops"]) & more == more - ({"clip"} if label == AC else set()), label    # a text screen
    other = {"engine": "pinball2000", "title": "a game of no runtime here"}
    assert not S.plays_blocks(other)
    assert S.problems({"vars": [], "timers": [], "scripts": []}, {}, other) == [
        "a game of no runtime here's runtime does not play modes made of blocks yet."]


def test_the_pinheck_games_play_blocks_but_no_files_of_the_modes_own(mk):
    """pinHeck (padblocks.c) plays only the card's own sounds; its game keeps no feature modes of its own."""
    S = mk.spk()
    for label in PINHECK:
        port = mk.load_port(label)
        assert S.plays_blocks(port), label
        cat = S.catalogue(port)
        assert "combo" in cat["hats"] and "light_show" in cat["ops"] and "jjp_sound" in cat["ops"]
        assert not {"sound", "music"} & set(cat["ops"]), label
        assert "stock" not in cat["conds"] and "played" not in cat["hats"]
        assert ("jjp_coil" in cat["ops"]) == bool(port.get("coils") or port.get("coil_holds")), label


def test_the_pinheck_proof_keeps_to_each_games_blocks(mk, proof):
    """proof_spkblocks on pinHeck: numbered switches, no blocks the game lacks, none of their lines expected."""
    S = mk.spk()
    for label in PINHECK:
        port = mk.load_port(label)
        cat = S.catalogue(port)
        blk, two, _nm = proof.programs(port)
        ops = set()
        for prog in (blk, two):
            assert S.problems(prog, mk.blocks_names(port), port) == [], label
            for sc in prog["scripts"]:
                S.jb()._walk(sc["do"], lambda b, _p: ops.add(b["op"]), [])
        assert ops <= set(cat["ops"]) and not {"sound", "music"} & ops, label
        want = proof.expect(port)
        assert "a file of the mode's own" not in want and "BLK: its lit switch switch_21: start" in want
        assert ("TWO: coil " in want) == ("jjp_coil" in cat["ops"]), label
        assert proof.prove_at(port)[:2] == ["26:sw20", "27.5:sw21"] and "43.5:drain" in proof.prove_at(port)


def test_the_interpreter_reads_the_words_pb_writes(mk):
    """padblocks_proc.WORDS is PB's list (the compiler is PB's, with Spooky's names): one meaning a word."""
    pbk = _load("pad_padblocks_proc_t2039a", os.path.join(MODES, "proc", "padblocks_proc.py"))
    assert list(pbk.WORDS) == list(mk.spk().pb().WORDS)


def test_stock_is_the_games_feature_modes(mk):
    S = mk.spk()
    rm = S.stock_modes(mk.load_port(RM))
    assert "AdventurePickleRick" in rm and "MeeseeksMania" in rm
    assert not {"BaseGameMode", "Skillshot", "TiltController", "Ship", "BallSave"} & set(rm)
    ac = S.stock_modes(mk.load_port(AC))
    assert "aliceMode" in ac and "SkillshotMode" not in ac and "tcpclient" not in ac
    lt = S.stock_modes(mk.load_port(LOONEY[0]))      # Looney Tunes: the type 3 modes, not the service menu's
    assert "anvil_multiball" in lt and "tazmania" in lt
    assert not {"trough", "skillshot", "settings_editor", "switch_test"} & set(lt)
    assert not [m for m in lt if m.endswith("_tool")]


def test_the_proof_uses_every_block_the_runtime_offers(mk, proof):
    S, J = mk.spk(), mk.spk().jb()
    port = mk.load_port(RM)
    cat = S.catalogue(port)
    used = {"hats": set(), "ops": set(), "values": set(), "conds": set()}
    blk, two, _nm = proof.programs(port)
    # PAD-2369's blocks have a proof of their own
    newer = _load("pad_proof_pad2369_t2039", os.path.join(MODES, "proc", "proof_pad2369.py")).programs(
        "a", "b", "c.mp4", own=sorted(port["game_shows"])[0])
    saver = _load("pad_proof_pad2743_t2039", os.path.join(MODES, "proc", "proof_pad2743.py")).program("a", "b", "c", "d")
    for prog in (blk, two, saver) + tuple(newer):
        for s in prog["scripts"]:
            used["hats"].add(s["hat"]["kind"])

            def st(b, _p):
                used["ops"].add(b["op"])
                for v in J._values({k: x for k, x in b.items() if k not in ("then", "else")}):
                    used["values" if v.get("k") in cat["values"] else "conds"].add(v.get("k"))
            J._walk(s["do"], st, [])
    place = {"game_mode", "place_pass"}      # PAD-2042's place proof plays these (tests/test_pad2042_jjp_spooky_place.py)
    place.add("drop")                        # PAD-2691's plays it: proc/proof_pad2691.py
    place.add("drop_hit")                    # PAD-2789's plays it: proc/proof_pad2789.py
    place.add("drops")                       # PAD-2748's plays it: proc/proof_pad2748.py
    place.add("my")                          # PAD-2711: expanded before a build, tests/test_pad2711_my_blocks.py
    for k in used:
        assert used[k] == set(cat[k]) - place, k


def test_the_proof_modes_check_clean_and_stage_the_interpreter(mk, proof, tmp_path):
    port = mk.load_port(RM)
    assert proof.main(RM, str(tmp_path)) == 0
    pad = tmp_path / "pad"
    assert (pad / "padblocks_proc.py").is_file() and (pad / "modes" / "1_blk.blk").is_file()
    assert (pad / "modes" / "hit.wav").is_file() and (pad / "modes" / "tune.wav").is_file()
    blk = (pad / "modes" / "1_blk.blk").read_text()
    assert blk.count("\nbs ") == len(proof.programs(port)[0]["scripts"])
    assert "\nbstock " in blk and "\nbsw 'leftInlane 'rightInlane 'leftOrbit 'spinner\n" in blk


def test_a_problem_in_the_blocks_stops_the_build(mk, proof, tmp_path):
    port = mk.load_port(RM)
    proof.write_modes(port, str(tmp_path))
    bad = {"vars": [], "timers": [], "scripts": [{"hat": {"kind": "shot", "shot": "noSuchSwitch", "when": "running"},
                                                  "do": [{"op": "score", "points": {"k": "num", "v": 5}}]}]}
    (tmp_path / "2_two.blocks.json").write_text(json.dumps(bad))
    _modes, problems = mk.check_modes(str(tmp_path), port)
    assert problems and all(p.startswith("2_two.mode: ") for p in problems)


def test_a_mode_its_blocks_start_needs_no_start_switch(mk, proof, tmp_path):
    port = mk.load_port(RM)
    _modes, problems = proof.write_modes(port, str(tmp_path))
    assert problems == []                       # TWO has no start of its own: BLK's blocks start it (PAD-2240)
    (tmp_path / "1_blk.blocks.json").write_text(json.dumps({"vars": [], "timers": [], "scripts": [
        {"hat": {"kind": "mode_start"}, "do": [{"op": "score", "points": {"k": "num", "v": 5}}]}]}))
    _modes, problems = mk.check_modes(str(tmp_path), port)
    assert any(p.startswith("2_two.mode: no start rule") for p in problems), problems


# ============================================================================ the app
@pytest.fixture
def sm(tmp_path, monkeypatch):
    monkeypatch.setenv("PAD_SPOOKY_MODES_DIR", str(tmp_path / "spooky_modes"))
    from pinball_decryptor.plugins.spooky import custom_modes
    return custom_modes


def test_new_duplicate_and_delete_carry_the_blocks(sm):
    assert sm.plays_blocks(RM)
    fn = sm.new_mode(RM, "Spin", "blocks")
    assert sm.mode_kind(RM, fn) == "blocks" and sm.read_blocks(RM, fn)["scripts"]
    dup = sm.duplicate_mode(RM, fn)
    assert sm.mode_kind(RM, dup) == "blocks"
    assert sm.read_blocks(RM, dup) == sm.read_blocks(RM, fn)
    sm.delete_mode(RM, fn)
    assert not os.path.exists(sm.blocks_path(RM, fn))
    assert sm.mode_kind(RM, sm.new_mode(RM, "Plain")) == "form"


def test_the_names_the_editor_offers(sm):
    nm = sm.blocks_names(sm.mk().load_port(RM), "")
    assert nm["kit"] == "spk" and "leftInlane" in nm["shots"] and "knocker" in nm["coils"]
    assert "garageFlasher" in nm["holds"] and "Skillshot" in nm["played"]
    assert any(s.get("lamps") == "antigravityMeter%d" for s in nm["strips"]) or nm["strips"]


def test_the_tab_offers_blocks_on_spooky():
    js = _read("pinball_decryptor", "webui", "static", "js", "tabs", "modes_jjp.js")
    assert "SPK_KINDS" in js and "blocks_ok" in js
    blocks = _read("pinball_decryptor", "webui", "static", "js", "tabs", "modes_blocks.js")
    assert '"spk"' in blocks
    py = _read("pinball_decryptor", "webui", "modes_spooky.py")
    assert "def spk_blocks_save" in py


# ============================================================================ the runtime on a stand-in game
class _Sw(object):
    def __init__(self, name, number=0):
        self.name, self.number = name, number


class _Item(object):
    def __init__(self, name, calls):
        self.name, self.calls = name, calls

    def pulse(self, ms=None):
        self.calls.append(("pulse", self.name, ms))

    def patter(self, on_time, off_time, original_on_time=0, now=True):
        self.calls.append(("patter", self.name, on_time, off_time))

    def disable(self):
        self.calls.append(("disable", self.name))


class _LEDs(object):
    def __init__(self):
        self.on = {}

    def enable(self, name, priority, color):
        self.on[name] = color

    def disable(self, name, priority):
        self.on.pop(name, None)

    def run_script(self, *a, **k):
        pass

    def stop_script(self, *a, **k):
        pass


class _Player(object):
    score = 0


class _Mode(object):
    Game = 2

    def __init__(self, game, priority, mode_type=3):
        self.game, self.priority, self.mode_type = game, priority, mode_type
        self.handlers = []

    def add_switch_handler(self, name, event_type, delay, handler):
        self.handlers.append((name, event_type, handler))

    def mode_tick(self):
        return None


class Skillshot(object):
    pass


class _Game(object):
    def __init__(self, port):
        self.switches = [_Sw(n, i) for i, n in enumerate(port["switches"])]
        self.calls = []
        self.leds = [_Item(n, self.calls) for n in port["lamps"]]
        self.LEDs = _LEDs()
        self.coils = [_Item(n, self.calls) for n in port["coils"]]
        self.player = _Player()
        self.game_tilted = False
        self.modes = []
        self.ball = 1
        self.played = []
        self.trough = types.SimpleNamespace(num_balls_in_play=1)
        self.ball_save = types.SimpleNamespace(start=lambda *a, **k: self.calls.append(("ball_save",) + a),
                                               disable=lambda *a, **k: None)

        def add_balls(n):
            self.trough.num_balls_in_play += n
            return n
        self.trough.add_balls = add_balls
        self.sound = types.SimpleNamespace(
            sounds={n: {"is_voice": False} for n in port["sounds"]}, music={},
            play_voice=lambda k: self.played.append(("voice", k)), play=lambda k: self.played.append(("sfx", k)),
            register_sound=lambda k, p, is_voice=False: self.sound.sounds.__setitem__(k, {"is_voice": is_voice}),
            register_music=lambda k, p: self.sound.music.__setitem__(k, p),
            play_music=lambda k, loops=-1: self.played.append(("music", k)),
            stop_music=lambda: self.played.append(("music", None)))

    def current_player(self):
        return self.player

    def score(self, points):
        self.player.score += points
        return points


@pytest.fixture
def played(mk, proof, tmp_path, monkeypatch):
    """The proof's switches on the runtime with the proof's modes -> (runtime, game, the mode log)."""
    port = mk.load_port(RM)
    assert proof.main(RM, str(tmp_path)) == 0
    logf = tmp_path / "padmodes.log"
    monkeypatch.setenv("PAD_MODES_LOG", str(logf))
    pm = _load("pad_padmodes_proc_t2039", str(tmp_path / "pad" / "padmodes_proc.py"))
    clock = [1000.0]
    monkeypatch.setattr(pm.time, "time", lambda: clock[0])
    game = _Game(port)
    modes, title = pm.load_modes(game, str(tmp_path / "pad" / "modes"))
    assert [m["blocks"] is not None for m in modes] == [True, True]
    monkeypatch.setattr(pm, "panel_layer", lambda g, m, secs, scr=None: ("panel", m["title"], secs, scr))
    r = pm._runtime_class(_Mode)(game, modes, title)

    def wait(secs):
        end = clock[0] + secs
        while clock[0] < end:
            clock[0] += 0.05
            r.mode_tick()
    r.evt_game_starting()
    r.evt_ball_starting()
    wait(0.5)
    game.modes.append(Skillshot())            # the game's skill shot starts once the ball is in play
    wait(0.5)
    shots = {}
    for w in proof.SWITCHES.split():
        if w.startswith("wait:"):
            wait(float(w[5:]))
            continue
        if w == "drain":
            game.trough.num_balls_in_play -= 1
            if game.trough.num_balls_in_play <= 0:
                wait(0.2)
                r.evt_ball_ending()
        else:
            r.pad_switch(_Sw(w))
        shots.setdefault(w, (r.layer, dict(game.LEDs.on)))
        wait(2.5)
    return r, game, logf.read_text(), shots


def test_the_proof_plays_on_the_runtime(played, proof, tmp_path):
    _r, _game, text, _shots = played
    missing = [e for e in proof.EXPECT if e not in text]
    assert missing == [], missing


def test_what_the_blocks_did_to_the_game(played):
    r, game, text, shots = played
    blk, two = r.pad_modes
    assert not blk["running"] and not two["running"]
    assert ("pulse", "knocker", None) in game.calls
    assert ("patter", "garageFlasher", 8, 24) in game.calls and ("disable", "garageFlasher") in game.calls
    assert ("sfx", "pad_sound_hit.wav") in game.played and ("music", "pad_music_tune.wav") in game.played
    assert game.player.score >= 100000 + 2000
    assert shots["leftInlane"][1].get("leftInlaneCircle") in ("ffd000", "000000")   # lit to start, blinking
    started = shots["rightInlane"]
    assert started[1].get("leftRampTriangle") == "00ff40" and "leftInlaneCircle" not in started[1]
    title, scr = started[0][1], started[0][3]
    assert title == "BLK 1" and scr[0] is True and scr[2][0] == ("BLOCKS 1", 0x40c0ff)
    assert scr[2][1][0] == "SHOOT A OR C" and scr[2][3][0] == "BALLS 1"
    assert any(k.startswith("antigravityMeter") for k in started[1])
    assert game.LEDs.on == {}                 # everything handed back at the end
    assert "a block failed" not in text


def test_a_new_game_forgets_the_last(played):
    r, game, text, _shots = played
    blk = r.pad_modes[0]["blocks"]
    blk.var[1] = 7
    r.evt_game_starting()
    assert blk.var == [0] * len(blk.var) and blk.lit is None and blk.shows == {}


def test_the_interpreter_is_python2(mk):
    import re
    for f in ("padblocks_proc.py", "proof_spkblocks.py"):
        src = open(os.path.join(MODES, "proc", f), encoding="utf-8").read()
        assert not re.search(r"(?<![\"'])\bf[\"']", src) and "nonlocal" not in src and ":=" not in src, f
        assert "print(" not in src or f == "proof_spkblocks.py"


# ============================================================================ the Unity runtime (PadBlocks.cs)
def _mono():
    """A way to run a shell line with mcs and mono -> (run(line) -> CompletedProcess, path(windows path) -> its
    path there), or None: here (Linux), or WSL's Ubuntu on Windows."""
    if sys.platform != "win32":
        if shutil.which("mcs") and shutil.which("mono"):
            return (lambda line: subprocess.run(["bash", "-c", line], capture_output=True, text=True, timeout=300),
                    lambda p: p)
        return None
    if not shutil.which("wsl"):
        return None

    def path(p):
        p = os.path.abspath(p).replace("\\", "/")
        return "/mnt/%s%s" % (p[0].lower(), p[2:])

    def run(line):
        return subprocess.run(["wsl", "-d", "Ubuntu", "-u", "root", "--", "bash", "-c", line], capture_output=True,
                              text=True, timeout=300, env=dict(os.environ, MSYS_NO_PATHCONV="1"))
    try:
        if run("command -v mcs && command -v mono").returncode != 0:
            return None
    except Exception:
        return None
    return run, path


@pytest.fixture(scope="module")
def standin(tmp_path_factory):
    """PadBlocks.cs and BlocksStandIn.cs built with mcs -> (run, path, the exe)."""
    m = _mono()
    if m is None:
        pytest.skip("no mcs and mono here (WSL Ubuntu: apt install mono-mcs mono-runtime)")
    run, path = m
    exe = tmp_path_factory.mktemp("standin") / "standin.exe"
    u = os.path.join(MODES, "unity")
    got = run("mcs -nologo -out:'%s' '%s' '%s' '%s'" % (path(str(exe)), path(os.path.join(u, "PadBlocks.cs")),
                                                    path(os.path.join(u, "PadCode.cs")),
                                                    path(os.path.join(u, "BlocksStandIn.cs"))))
    assert got.returncode == 0, got.stdout + got.stderr
    return run, path, exe


@pytest.mark.parametrize("label", UNITY)
def test_the_unity_runtime_plays_the_proof(standin, mk, proof, tmp_path, label):
    run, path, exe = standin
    port = mk.load_port(label)
    assert proof.main(label, str(tmp_path)) == 0
    played = proof.picks(port)[4]
    sws = " ".join("'%s'" % w for w in proof.switches(port).split())
    got = run("mono '%s' '%s' '%s' %s" % (path(str(exe)), path(str(tmp_path / "pad" / "modes")), played, sws))
    assert got.returncode == 0, got.stderr
    text = got.stdout
    missing = [e for e in proof.expect(port) if e not in text]
    assert missing == [], missing
    assert "a block failed" not in text and "a block this runtime does not play" not in text
    assert text.strip().splitlines()[-1].startswith("END lamps 0 running 0 score ")    # all handed back


def test_the_unity_build_compiles_the_interpreter():
    sh = _read("tools", "spooky_emu", "modes", "unity", "build.sh")
    assert '"$HERE/PadBlocks.cs"' in sh
    cs = _read("tools", "spooky_emu", "modes", "unity", "PadModes.cs")
    for hook in ("Blocks.GameStart()", "Blocks.BallStart()", "Blocks.BallEnd()", "Blocks.Switch(", "Blocks.Started(m)",
                 "Blocks.AnyShot(m, ", "Blocks.Ended(m, ", "Blocks.Tick()"):
        assert hook in cs, hook


# ============================================================================ the Godot runtime (pad_blocks.gd)
GODOT_DIR = os.path.join(MODES, "godot")


def _godot():
    """A way to run Godot 4 headless -> (run(args) -> CompletedProcess, path(windows path) -> its path there), or
    None: PAD_GODOT or godot on PATH here (Linux), or a Godot_v4* in WSL Ubuntu's /opt on Windows."""
    if sys.platform != "win32":
        exe = os.environ.get("PAD_GODOT") or shutil.which("godot") or shutil.which("godot4")
        if not exe:
            import glob
            found = sorted(glob.glob("/opt/Godot_v4*_linux.x86_64"))
            exe = found[-1] if found else None
        if not exe:
            return None
        return (lambda args: subprocess.run([exe] + args, capture_output=True, text=True, timeout=300,
                                            env=dict(os.environ, GODOT_SILENCE_ROOT_WARNING="1")),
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
    return (lambda args: wsl("GODOT_SILENCE_ROOT_WARNING=1 '%s' %s" % (exe, " ".join("'%s'" % a for a in args))),
            path)


@pytest.fixture(scope="module")
def godot(tmp_path_factory):
    g = _godot()
    if g is None:
        pytest.skip("no Godot 4 here (Linux: PAD_GODOT or godot on PATH; Windows: /opt/Godot_v4* in WSL Ubuntu)")
    proj = tmp_path_factory.mktemp("gdproj")
    (proj / "project.godot").write_text("")
    return g, proj


def _godot_story(godot, proof, mk, label, out):
    (run, path), proj = godot
    port = mk.load_port(label)
    assert proof.main(label, str(out)) == 0
    args = ["--headless", "--path", path(str(proj)), "--script", path(os.path.join(GODOT_DIR, "BlocksStandIn.gd")),
            "--", path(os.path.join(GODOT_DIR, "pad_blocks.gd")), path(str(out / "pad" / "modes")),
            proof.picks(port)[4]] + proof.switches(port).split()
    got = run(args)
    assert got.returncode == 0, got.stdout + got.stderr
    assert "SCRIPT ERROR" not in got.stdout + got.stderr and "Parse Error" not in got.stdout + got.stderr
    return port, [ln for ln in got.stdout.splitlines() if ln.strip() and not ln.startswith("Godot Engine")]


@pytest.mark.parametrize("label", LOONEY)
def test_the_godot_runtime_plays_the_proof(godot, mk, proof, tmp_path, label):
    port, lines = _godot_story(godot, proof, mk, label, tmp_path)
    text = "\n".join(lines)
    missing = [e for e in proof.expect(port) if e not in text]
    assert missing == [], missing
    assert "a block this runtime does not play" not in text and "cannot be read" not in text
    assert lines[-1].startswith("END lamps 0 running 0 score ")     # all handed back


def test_the_godot_and_unity_interpreters_say_the_same(godot, standin, mk, proof, tmp_path):
    """The same modes and story on both stand-ins: the same lines, word for word."""
    label = LOONEY[0]
    _port, lines = _godot_story(godot, proof, mk, label, tmp_path)
    run, path, exe = standin
    port = mk.load_port(label)
    sws = " ".join("'%s'" % w for w in proof.switches(port).split())
    got = run("mono '%s' '%s' '%s' %s" % (path(str(exe)), path(str(tmp_path / "pad" / "modes")), proof.picks(port)[4],
                                          sws))
    assert got.returncode == 0, got.stderr
    assert lines == [ln for ln in got.stdout.splitlines() if ln.strip()]


def test_the_godot_interpreter_reads_the_words_pb_writes(mk):
    import re
    gd = _read("tools", "spooky_emu", "modes", "godot", "pad_blocks.gd")
    words = re.search(r"const WORDS := \[(.*?)\]", gd, re.S).group(1)
    assert re.findall(r'"([^"]+)"', words) == list(mk.spk().pb().WORDS)
    code = re.sub(r'"(?:[^"\\\n]|\\.)*"', '""', gd)          # no strings,
    code = "\n".join(ln.split("#", 1)[0] for ln in code.splitlines())  # no comments:
    assert not re.search(r"\bwhen\b", code)                     # "when" is a keyword from Godot 4.3


def test_pad_modes_gd_calls_the_blocks():
    gd = _read("tools", "spooky_emu", "modes", "godot", "pad_modes.gd")
    for hook in ("blocks.game_start()", "blocks.ball_start()", "blocks.ball_end()", "blocks.switch(",
                 "blocks.started(m)", "blocks.any_shot(m, ", "blocks.ended(m, why)", "blocks.tick()",
                 'load(here.path_join("pad_blocks.gd"))', ": FAIL - its blocks",
                 "blocks, %d script(s), %d variable(s), %d timer(s), %d file(s)"):
        assert hook in gd, hook
    for f in ("b_now", "b_log", "b_playing", "b_in_game", "b_can_start", "b_start", "b_stop", "b_award", "b_balls",
              "b_player", "b_multiball", "b_ball_save", "b_game_sound", "b_file_sound", "b_music", "b_coil",
              "b_paint", "b_game_modes", "b_redraw"):
        assert "\nfunc %s(" % f in gd.replace("\r\n", "\n"), f
    # the panel: hidden when the blocks say so, their progress in place of the total, their text lines
    assert 'not shown["blocks"]["panel_on"]' in gd and "_draw_lines(" in gd


@pytest.mark.parametrize("label", LOONEY)
def test_the_godot_stage_ships_the_interpreter(mk, proof, tmp_path, label):
    assert proof.main(label, str(tmp_path)) == 0
    pad = tmp_path / "pad"
    for f in ("pad_modes.gd", "pad_blocks.gd", "modes/1_blk.blk", "modes/2_two.blk", "modes/1_blk.mode"):
        assert (pad / f).is_file(), f
    blk = (pad / "modes" / "1_blk.blk").read_text()
    assert "\nbcoil 'KNOCKER\n" in blk and "\nbsw 'inlane_right 'inlane_left 'marvin_orbit 'spinner\n" in blk
