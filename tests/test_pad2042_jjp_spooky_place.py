"""PAD-2042: Jersey Jack and Spooky modes can run in the place of one of the game's own modes, as on Spike 2 and
Pinball Brothers (PAD-2038): the Blocks hat "When the game starts one of its modes" (game_mode) and its "Let the
game's mode run" statement (place_pass).

Jersey Jack: the C++ a blocks mode compiles to (API 15: place_of, place, jm_place_pass) and the runtime's hold on the
game's Mode/MultiballRule start (tools/jjp_emu/jjpmodes.c; proven on the rig, tools/jjp_emu/proof/pad2042).
Spooky: P-ROC titles (padblocks_proc.py over the game's mode queue), played here on a stand-in game the way the rig
proof (tools/spooky_emu/modes/proc/proof_place.py) plays Rick and Morty.
"""
import importlib.util
import io
import os
import re
import sys
import types

import pytest

from pinball_decryptor.plugins.jjp import block_modes as J
from pinball_decryptor.plugins.jjp import custom_modes as JCM

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JJP = os.path.join(ROOT, "tools", "jjp_emu")
SPK = os.path.join(ROOT, "tools", "spooky_emu", "modes")
RM = "rick_and_morty-2022.09.02"


def _read(*p):
    with open(os.path.join(ROOT, *p), encoding="utf-8") as f:
        return f.read()


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _n(v):
    return {"k": "num", "v": v}


def _prog(*scripts, vars_=()):
    return J.normalize({"vars": [{"name": v, "reset": "kept"} for v in vars_], "scripts": list(scripts)})


PLACE = {"hat": {"kind": "game_mode", "mode": 0, "name": "cl_mode"}, "do": [{"op": "start_mode"}, {"op": "place_pass"}]}


# ============================================================================ Jersey Jack: the blocks
def test_jjp_blocks_offer_the_hat_and_the_statement():
    assert "game_mode" in J.HATS and "game_mode" in J.IDLE_HATS and "place_pass" in J.OPS
    assert J.hat_words({"kind": "game_mode", "name": "cl_mode"}) == "when the game starts its cl_mode (in its place)"
    assert J.stmt_words({"op": "place_pass"}) == "Let the game's mode run"


def test_jjp_place_compiles_to_api_15_in_the_structs_order():
    prog = _prog(PLACE, {"hat": {"kind": "every", "seconds": 1}, "do": [{"op": "score", "points": _n(10)}]},
                 {"hat": {"kind": "ball_end"}, "do": [{"op": "log", "text": "x"}]})
    assert J.problems(prog, {}) == []
    cpp = J.to_cpp(prog)
    assert "static void place(const char *name, const char *cls)" in cpp
    assert 'if (jm_is(name, "cl_mode") || jm_is(cls, "cl_mode")) {   // script 1' in cpp
    assert "jm_place_pass();" in cpp
    reg = [ln for ln in cpp.splitlines() if ln.startswith("JM_REGISTER")][0]
    fields = re.findall(r"\.(\w+) =", reg)
    assert fields[-2:] == ["place_of", "place"] and '.place_of = " cl_mode "' in reg
    hdr = _read("tools", "jjp_emu", "modes", "sdk", "jjp_mode.h")
    order = re.findall(r"\(\*(\w+)\)|const char \*(?:const \*)?(\w+);", hdr.split("struct jm_mode {")[1].split("\n};")[0])
    order = [a or b for a, b in order]
    assert [f for f in order if f in fields] == fields[1:]     # C++20 designated initializers: the struct's order
    assert re.search(r"#define JM_API (1[5-9]|[2-9][0-9])\b", hdr) and "void jm_place_pass(void);" in hdr


def test_jjp_place_checks():
    none = J.problems(_prog({"hat": {"kind": "game_mode"}, "do": [{"op": "start_mode"}]}), {})
    assert any("none of the game's modes is picked" in p for p in none)
    idle = J.problems(_prog({"hat": {"kind": "game_mode", "name": "cl_mode"}, "do": [{"op": "log", "text": "x"}]}), {})
    assert any("starts nothing" in p for p in idle)
    stray = J.problems(_prog({"hat": {"kind": "mode_start"}, "do": [{"op": "place_pass"}]}), {})
    assert any("Let the game's mode run" in p for p in stray)


def test_jjp_runtime_holds_the_games_start_for_a_place_script():
    c = _read("tools", "jjp_emu", "jjpmodes.c")
    assert "if (in_game() && place_hold(self, h, what)) return 1;" in c
    assert "JMAPI void jm_place_pass(void)" in c and "place_tick(ig);" in c
    assert "the ball ended before it was decided - not started" in c
    assert re.search(r"\\.\(idle\|game_mode\|place\)", _read("tools", "jjp_emu", "mkjjpmodes.py"))
    assert "has no Mode class whose start could be held off" in _read("tools", "jjp_emu", "mkjjpmodes.py")


def test_jjp_editor_gets_the_games_modes_to_pick():
    port = JCM.load_port("Wonka-v03.03") if hasattr(JCM, "load_port") else None
    if not port:
        pytest.skip("no Wonka port")
    names = JCM.blocks_names(port, None)
    assert names["places"] and names["places"][0]["id"] == 0
    assert "cl_mode" in [p["name"] for p in names["places"]]
    assert JCM.blocks_names(dict(port, engine="proc"), None)["places"] == []
    js = _read("pinball_decryptor", "webui", "static", "js", "tabs", "modes_blocks.js")
    assert "...((ch.places || []).length ? [{ kind: \"game_mode\"" in js


# ============================================================================ Spooky: the blocks
@pytest.fixture(scope="module")
def spk():
    sys.path.insert(0, SPK)
    import spkblocks
    return spkblocks


@pytest.fixture(scope="module")
def mk():
    return _load("pad_mkspkmodes_t2042", os.path.join(SPK, "mkspkmodes.py"))


#: the titles whose runtime sees the game start its modes (one call each), and the ones that have none
PLACE_YES = (RM, "scooby_doo-2025.12.01.09", "beetlejuice-2026.09.15.11", "texas_chainsaw-1.00",
             "legends_of_tera-2025.10.08")
PLACE_NO = ("halloween_78-1.18.1", "ultraman-1.18", "evil_dead-2026.07.15", "jetsons-V004")


def test_spooky_offers_place_where_its_runtime_plays_it(spk, mk):
    from pinball_decryptor.plugins.spooky import custom_modes as SCM
    for label in PLACE_YES:
        port = mk.load_port(label)
        cat = spk.catalogue(port)
        assert "game_mode" in cat["hats"] and "place_pass" in cat["ops"], label
        assert "in_place_of" not in mk.keys_not_here(port), label
        assert len(SCM.blocks_names(port, None)["places"]) == len(port["game_modes"]), label
    for label in PLACE_NO:
        port = mk.load_port(label)
        cat = spk.catalogue(port)
        assert "game_mode" not in cat["hats"] and "place_pass" not in cat["ops"], label
        assert "in_place_of" in mk.keys_not_here(port), label
        assert SCM.blocks_names(port, None)["places"] == [], label
    port = mk.load_port(RM)
    assert "game_mode" not in spk.catalogue(dict(port, game_modes=[]))["hats"]
    names = SCM.blocks_names(port, None)
    assert {"id": port["game_modes"].index("Skillshot"), "name": "Skillshot"} in names["places"]
    why = mk._not_here("in_place_of", mk.load_port("halloween_78-1.18.1"))
    assert "starts itself in its own code" in why


def test_unity_and_godot_runtimes_hold_the_games_start(spk):
    u = os.path.join(SPK, "unity")
    rd = lambda *p: io.open(os.path.join(*p), encoding="utf-8").read()
    core, blk = rd(u, "PadModes.cs"), rd(u, "PadBlocks.cs")
    # the detour: the game's method jumps to ours; ours calls the game's with its bytes put back
    assert "class Detour" in core and "jump[0] = 0x48; jump[1] = 0xB8;" in core
    assert "public bool PlaceHold(string[] names, Action go)" in core and "m.InPlace" in core
    assert '"in_place_of"' in core and "Glue.Place(this)" in core
    assert "public bool Place(string[] names, Action go)" in blk and "held off again" in blk
    for g, call in (("glue_scooby.cs", "append_message"), ("glue_bj.cs", "append_message"),
                    ("glue_pc.cs", "add_mode")):
        t = rd(u, g)
        assert "PlaceHold(new[]" in t and call in t, g
    assert "starts its modes in their own code" in rd(u, "glue_pc.cs")
    assert "public static string Place(PadRuntime r)" in rd(u, "glue_ed.cs")
    gd = rd(SPK, "godot", "pad_modes.gd")
    assert "func place_hold(name) -> bool:" in gd and 'cfg.get("in_place_of"' in gd
    assert "super.add(_name)" in gd and "set_script" in gd
    gb = rd(SPK, "godot", "pad_blocks.gd")
    assert "func place(" in gb and "held off again" in gb


def test_spooky_place_lines_and_checks(spk, mk):
    port = mk.load_port(RM)
    prog = _prog(dict(PLACE, hat={"kind": "game_mode", "name": "Skillshot"}))
    assert spk.problems(prog, {}, port) == []
    lines = spk.blk_lines(prog, port)
    assert "bgm 'Skillshot" in lines and "bs place 0 2 startm pass" in lines
    by_id = _prog(dict(PLACE, hat={"kind": "game_mode", "mode": port["game_modes"].index("Portal")}))
    assert "bgm 'Portal" in spk.blk_lines(by_id, port)
    bad = spk.problems(_prog(dict(PLACE, hat={"kind": "game_mode", "name": "Nope"})), {}, port)
    assert any("Nope is not one of" in p for p in bad)
    twice = spk.problems(_prog(dict(PLACE, hat={"kind": "game_mode", "name": "Skillshot"}),
                               dict(PLACE, hat={"kind": "game_mode", "name": "Skillshot"})), {}, port)
    assert any("another script already runs in the place of the game's Skillshot" in p for p in twice)


def test_unity_start_hooks_and_what_cannot_be_replaced(spk, mk):
    u = os.path.join(SPK, "unity")
    rd = lambda *p: io.open(os.path.join(*p), encoding="utf-8").read()
    # Scooby-Doo and Beetlejuice modes that start themselves (the Skillshot on ball_start) are caught at start()
    for g in ("glue_scooby.cs", "glue_bj.cs"):
        t = rd(u, g)
        assert "PlaceStarts(r)" in t and "StartHook(" in t and "static int PlaceStart(" in t, g
    assert "PlaceLate = true" in rd(u, "PadBlocks.cs") and "public bool PlaceClaims(" in rd(u, "PadModes.cs")
    assert "locked_in = true" in rd(u, "glue_scooby.cs")      # a late Skillshot counts as plunged
    # Beetlejuice's Skillshot launches the ball and starts the base modes: it always runs
    assert "m is Skillshot_mode" in rd(u, "glue_bj.cs")
    bj = mk.load_port("beetlejuice-2026.09.15.11")
    bad = spk.problems(_prog(dict(PLACE, hat={"kind": "game_mode", "name": "Skillshot_mode"})), {}, bj)
    assert any("nothing can take the place of" in p and "launches the ball" in p for p in bad)
    assert spk.problems(_prog(dict(PLACE, hat={"kind": "game_mode", "name": "MYSTERY AWARD"})), {}, bj) == []
    assert "launches the ball" in mk.check_value("in_place", "Skillshot_mode", bj)
    assert mk.check_value("in_place", "MYSTERY AWARD", bj) is None
    # Texas Chainsaw makes its door modes, store, mystery ... when they start: offered all the same
    tcm = mk.load_port("texas_chainsaw-1.00")
    for m in ("graveMode", "storeMode", "mystery", "bonusBallMode", "hookLockMB"):
        assert m in tcm["game_modes"] and mk.check_value("in_place", m, tcm) is None, m
    assert "MadeWhenStarted()" in rd(u, "glue_pc.cs")
    # the rig proof: a ball ends only after a valid playfield hit; MYSTERY AWARD starts each Beetlejuice ball
    assert "pulses <n> (a valid playfield)" in rd(u, "rigrun.sh")
    assert '"MYSTERY AWARD"' in rd(SPK, "proof_place_spk.py")
    # Texas Chainsaw: its lanes light Mystery, the front scoop held starts it, until the runtime is asked
    assert "until:*)" in rd(u, "rigrun.sh") and "hold:*)" in rd(u, "rigrun.sh")
    pp = _load("pad_proof_place_spk_t2042", os.path.join(SPK, "proof_place_spk.py"))
    assert pp.switches_of("tcm").count("until:19:22,14,15,23") == 3
    assert "the game's mysteryMode: let run now" in pp.expect("tcm")


# ============================================================================ Spooky P-ROC: the runtime
class _Queue(list):
    """SkeletonGame's mode queue: every mode the game starts goes through add()."""

    def add(self, mode):
        self.append(mode)


class Skillshot(object):
    pass


@pytest.fixture
def placed(mk, tmp_path, monkeypatch):
    """proof_place.py's program on the P-ROC runtime over a stand-in Rick and Morty, ball by ball."""
    t2039 = _load("pad_t2039_for_2042", os.path.join(ROOT, "tests", "test_pad2039_spooky_blocks.py"))
    proof = _load("pad_proof_place_t2042", os.path.join(SPK, "proc", "proof_place.py"))
    port = mk.load_port(RM)
    assert proof.main(str(tmp_path)) == 0
    logf = tmp_path / "padmodes.log"
    monkeypatch.setenv("PAD_MODES_LOG", str(logf))
    pm = _load("pad_padmodes_proc_t2042", str(tmp_path / "pad" / "padmodes_proc.py"))
    clock = [1000.0]
    monkeypatch.setattr(pm.time, "time", lambda: clock[0])
    game = t2039._Game(port)
    game.modes = _Queue()
    modes, title = pm.load_modes(game, str(tmp_path / "pad" / "modes"))
    monkeypatch.setattr(pm, "panel_layer", lambda g, m, secs, scr=None: ("panel", m["title"], secs, scr))
    r = pm._runtime_class(t2039._Mode)(game, modes, title)

    def wait(secs):
        end = clock[0] + secs
        while clock[0] < end:
            clock[0] += 0.05
            r.mode_tick()

    def ball(no, hold):
        game.ball = no
        r.evt_ball_starting()
        wait(0.3)
        game.modes.add(Skillshot())
        wait(hold)
        r.evt_ball_ending()
        wait(0.3)
    r.evt_game_starting()
    counts = []
    for no, hold in ((1, 2), (2, 62), (3, 2)):      # PLACE runs 60 s
        ball(no, hold)
        counts.append(sum(isinstance(x, Skillshot) for x in game.modes))
    return r, game, logf.read_text(), counts, proof


def test_the_place_proof_plays_on_the_runtime(placed):
    r, game, text, counts, proof = placed
    missing = [e for e in proof.EXPECT if e not in text]
    assert missing == [], missing
    assert counts == [1, 2, 2]       # ball 1: at once; ball 2: after PLACE; ball 3: the ball ended first
    assert "a block failed" not in text


def test_pass_outside_a_place_script_is_ignored(placed):
    r, _game, _text, _counts, _proof = placed
    m = r.pad_modes[0]
    logged = []
    r.blocks.host.log = logged.append
    r.blocks.stmt(m, ("pass",))
    assert logged and "ignored" in logged[0]


def test_the_jjp_proofs_cpp_is_its_blocks():
    """proof/pad2042/run.sh builds the committed place.cpp: it is what the Modes tab makes of place.blocks.json."""
    import json
    from pinball_decryptor.plugins.jjp import block_modes as JB
    d = os.path.join(ROOT, "tools", "jjp_emu", "proof", "pad2042", "modes")
    with open(os.path.join(d, "place.blocks.json"), encoding="utf-8") as f:
        prog = json.load(f)
    with open(os.path.join(d, "place.cpp"), encoding="utf-8") as f:
        cpp = f.read()
    assert cpp.replace("\r\n", "\n").strip() == JB.to_cpp(prog).replace("\r\n", "\n").strip()
