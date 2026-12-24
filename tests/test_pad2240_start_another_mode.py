"""PAD-2240: a Start the mode / End the mode block can name another of the project's modes ("mode": its slug),
so one mode starts or ends another (a villain chooser). Every maker: Stern Spike 2 (a flag the target polls),
JJP (jm_start_mode / jm_end_mode), Pinball Brothers and Spooky (the startn / endn words). The Spooky players
and PB play it in tests/test_pad2039_spooky_blocks.py and tests/test_pad2035_pb_blocks.py's proofs."""
import os
import re
import sys

import pytest

from pinball_decryptor.plugins.stern import block_modes as BM
from pinball_decryptor.plugins.stern import blocks_sim as BS
from pinball_decryptor.plugins.jjp import block_modes as JB
from tests import test_stern_block_modes as T

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for p in (os.path.join(ROOT, "tools", "jjp_emu"), os.path.join(ROOT, "tools", "pb_modes")):
    if p not in sys.path:
        sys.path.insert(0, p)


def _start(mode=None, op="start_mode"):
    b = {"op": op}
    if mode is not None:
        b["mode"] = mode
    return b


# ------------------------------------------------------------------ Stern Spike 2

def test_stern_checks_the_named_mode():
    p = T.prog([{"hat": {"kind": "shot", "shot": "Left ramp", "when": "idle"}, "do": [_start("two")]}])
    assert not [x for x in BM.problems(p, modes=["two"]) if "mode" in x and "not" in x]
    assert any("not in this project (gone): pick it again" in x
               for x in BM.problems(T.prog([{"hat": {"kind": "shot", "shot": "Left ramp", "when": "idle"},
                                             "do": [_start("gone", "end_mode")]}]), modes=["two"]))
    assert any("starts a mode that is not one" in x
               for x in BM.problems(T.prog([{"hat": {"kind": "shot", "shot": "Left ramp", "when": "idle"},
                                             "do": [_start("no way!")]}]), modes=None))


def test_stern_c_sets_the_other_modes_flag_and_every_mode_polls_its_own():
    p = T.prog([{"hat": {"kind": "shot", "shot": "Left ramp", "when": "idle"}, "do": [_start("two")]},
                {"hat": {"kind": "shot", "shot": "Building", "when": "running"}, "do": [_start("two", "end_mode")]}])
    src = BM.to_c(p, "one")
    g = BM.go_ident("two")
    assert "%s = 1;" % g in src and "%s = 2;" % g in src
    assert re.search(r'weak, visibility\("hidden"\)\)\) \w+ %s\b' % g, src)
    assert "if (%s) {" % BM.go_ident("one") in src                       # its own flag, polled every tick
    # this mode's own slug, or none, is this mode as before
    assert BM.go_ident("one") + " = 1" not in BM.to_c(T.prog([{"hat": {"kind": "shot", "shot": "Left ramp",
                                                                       "when": "idle"}, "do": [_start("one")]}]), "one")


def test_stern_sim_says_it_asks_the_other_mode():
    p = T.prog([{"hat": {"kind": "shot", "shot": "Left ramp", "when": "idle"}, "do": [_start("two")]}])
    s = BS.Sim(p)
    s.shot("Left ramp")
    assert ("asks", "two", "start") in s.events


def test_stern_one_mode_hands_over_to_another_and_ends_it_on_the_desk(tmp_path):
    # the villain chooser: ONE runs, asks for TWO and ends itself in the same script; TWO starts at its next tick.
    # Asked while ONE still runs, TWO is refused as any start is: one base mode at a time. A layer runs beside.
    one = T.prog([
        {"hat": {"kind": "shot", "shot": "Left ramp", "when": "idle"}, "do": [{"op": "start_mode"}]},
        {"hat": {"kind": "shot", "shot": "Left ramp", "when": "running"}, "do": [_start("two")]},
        {"hat": {"kind": "shot", "shot": "Building", "when": "running"}, "do": [_start("two"), {"op": "end_mode"}]},
    ], name="ONE")
    two = T.prog([{"hat": {"kind": "mode_start"}, "do": [{"op": "log", "text": "two here"}]}], name="TWO")
    # a layer (Runs over other modes) starts while ONE runs, and ONE ends it
    three = T.prog([{"hat": {"kind": "mode_start"}, "do": [{"op": "log", "text": "three here"}]}], name="THREE",
                   layer=True)
    boss = T.prog([
        {"hat": {"kind": "shot", "shot": "Big loop", "when": "idle"}, "do": [{"op": "start_mode"}]},
        {"hat": {"kind": "shot", "shot": "Big loop", "when": "running"}, "do": [_start("three")]},
        {"hat": {"kind": "shot", "shot": "Building", "when": "running"}, "do": [_start("three", "end_mode")]},
    ], name="BOSS")
    out = T.play_many(tmp_path, {"one": one, "two": two, "three": three, "boss": boss},
                      "shot", "Left ramp", "shot", "Left ramp", "secs", 1, "shot", "Building", "secs", 1)
    (tmp_path / "b").mkdir()
    out2 = T.play_many(tmp_path / "b", {"three": three, "boss": boss},
                       "shot", "Big loop", "shot", "Big loop", "secs", 1, "shot", "Building", "secs", 1)
    assert "[THREE] START (another mode)" in out2 and "[THREE] three here" in out2
    assert re.search(r"\[THREE\] END.*another mode", out2), out2
    assert "[BOSS] END" not in out2                              # BOSS ran on under its layer
    assert "[TWO] not started: ONE is running" in out           # asked while ONE runs: refused, said
    assert "[TWO] START (another mode)" in out and "[TWO] two here" in out
    assert out.index("[ONE] END") < out.index("[TWO] START")


# ------------------------------------------------------------------ JJP

def _jprog(*do):
    return {"vars": [], "timers": [], "scripts": [{"hat": {"kind": "shot", "shot": "S", "when": "any"},
                                                   "do": list(do)}]}


def test_jjp_checks_and_codegen():
    names = {"modes": ["2_two"]}
    ok = JB.problems(_jprog(_start("2_two")), dict(names))
    assert not [x for x in ok if "mode" in x and "project" in x]
    assert any("not in this project (3_gone): pick it again" in x
               for x in JB.problems(_jprog(_start("3_gone", "end_mode")), dict(names)))
    cpp = JB.to_cpp(JB.normalize(_jprog(_start("2_two"), _start("2_two", "end_mode"))) if hasattr(JB, "normalize")
                    else _jprog(_start("2_two"), _start("2_two", "end_mode")), "one")
    assert 'jm_start_mode("2_two");' in cpp and 'jm_end_mode("2_two");' in cpp


def test_jjp_a_mode_another_starts_needs_no_start_rule(tmp_path):
    import mkjjpmodes as MK
    (tmp_path / "1_one.cpp").write_text('void x() { jm_start_mode("2_two"); }\n', encoding="utf-8")
    assert "2_two" in MK.modes_started_by_code(str(tmp_path))


# ------------------------------------------------------------------ Pinball Brothers (and Spooky's words)

def test_pb_words_and_cfg_lines(tmp_path):
    import pbblocks as B
    import proof_pbblocks as P
    import mkpbmodes as M
    assert B.WORDS[B.WORDS.index("startn"):][:2] == ("startn", "endn")              # appended: older words keep their numbers
    port = M.load_port("queen-2.1G")
    modes, problems = P.write_modes(port, str(tmp_path / "md"), False)
    assert problems == []                                   # TWO has no start rule: BLK starts it
    M.build_cfg(str(tmp_path / "md"), port, str(tmp_path / "vm"))
    cfg = (tmp_path / "vm" / "padmodes.cfg").read_text(encoding="utf-8")
    assert "file 1_blk" in cfg and "file 2_two" in cfg
    assert "startn '2_two" in cfg and "endn '2_two" in cfg


# ------------------------------------------------------------------ pinHeck (Spooky's MIPS games)

def test_pinheck_one_mode_starts_and_ends_another():
    pytest.importorskip("unicorn")
    from tests import test_spooky_modes_pinheck as H
    ph = H._load("t_pinheck_build_2240", os.path.join(H.PH_DIR, "pinheck.py"))
    mk = H._load("t_mkspkmodes_2240", os.path.join(H.MODES, "mkspkmodes.py"))
    port = mk.load_port("jetsons-V004")
    one = {"vars": [], "timers": [], "scripts": [
        {"hat": {"kind": "shot", "shot": "switch_20", "when": "idle"}, "do": [{"op": "start_mode"}]},
        {"hat": {"kind": "shot", "shot": "switch_40", "when": "running"}, "do": [_start("2_two")]},
        {"hat": {"kind": "shot", "shot": "switch_41", "when": "running"}, "do": [_start("2_two", "end_mode")]},
        {"hat": {"kind": "shot", "shot": "switch_0", "when": "running"}, "do": [_start("3_gone")]}]}
    two = {"vars": [], "timers": [], "scripts": [{"hat": {"kind": "mode_start"}, "do": [{"op": "log", "text": "two"}]}]}
    m1 = H._blocks_mode(mk, port, one)
    m2 = dict(H._blocks_mode(mk, port, two), file="2_two.mode", name="TWO")
    g = H._game(ph, port, [m1, m2])
    H._ball(g)
    g.switch(40)
    assert "starts the mode" not in g.log                   # BLK is not running: its hat waits
    g.switch(20)
    g.switch(40)
    assert "BLK starts the mode TWO" in g.log and "TWO: started by another mode" in g.log
    assert "TWO says: two" in g.log
    g.switch(41)
    assert "BLK ends the mode TWO" in g.log and "TWO: ended (another mode)" in g.log
    g.switch(0)
    assert "no such mode" in g.log


# ------------------------------------------------------------------ the editor's drop-down

def test_the_pb_tab_lists_the_other_modes(tmp_path, monkeypatch):
    import mkpbmodes  # noqa: F401  (the tab's own import path)
    from pinball_decryptor.plugins.pb import custom_modes as PM
    from tests.test_pb_custom_modes import _stand_in, _tab
    monkeypatch.setenv("PAD_PB_MODES_DIR", str(tmp_path / "home"))
    ports, upd = _stand_in(tmp_path, "queen-2.1G")
    monkeypatch.setattr(PM, "ports_dir", lambda: ports)
    t = _tab(upd)
    t._pb_publish = lambda **kw: None
    t.pb_refresh()
    two = t.pb_new("Two", "blocks")
    one = t.pb_new("One", "blocks")
    ch = t.state["pb"]["blocks"]["choices"]
    assert t.state["pb"]["open"] == one
    slugs = [m["slug"] for m in ch["modes"]]
    assert two[:-5] in slugs and one[:-5] not in slugs   # every other mode, never the open one


def test_the_editor_offers_the_mode_pick():
    src = open(os.path.join(ROOT, "pinball_decryptor", "webui", "static", "js", "tabs", "modes_blocks.js"),
               encoding="utf-8").read()
    assert "modeTarget" in src and "this mode" in src
