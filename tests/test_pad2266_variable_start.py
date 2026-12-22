"""PAD-2266: a blocks variable says where it starts.

``"start": 3`` is the number a variable holds first and goes back to at each reset; without one it is 0, as before. A
shared variable's start is given by the mode that owns it: a mode that shares it and gives none never undoes it.
"""
import importlib.util
import os
import re
import shutil
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_pad2039_spooky_blocks as T39                                                                # noqa: E402
import test_pad2234_jjp_var_changed as T34                                                              # noqa: E402
import test_stern_block_modes as TS                                                                     # noqa: E402
from test_pad2039_spooky_blocks import godot, standin                                                   # noqa: E402,F401
from pinball_decryptor.core import block_vars as BV                                                     # noqa: E402
from pinball_decryptor.plugins.jjp import block_modes as J                                              # noqa: E402
from pinball_decryptor.plugins.stern import block_modes as BM, blocks_sim, mode_script                  # noqa: E402

MODES = os.path.join(os.path.dirname(HERE), "tools", "spooky_emu", "modes")


def N(v):
    return {"k": "num", "v": v}


def V(name):
    return {"k": "var", "name": name}


def K(name):
    """The variable in thousands: a Stern score is paid in tens or more."""
    return {"k": "op", "op": "*", "a": N(1000), "b": V(name)}


def _paid(out):
    return [s // 1000 for s in TS.scores(out)]


def _tell(name):
    """Log the variable's value: a score is only paid while the mode runs, a log line always."""
    return [{"op": "if", "cond": {"k": "cmp", "op": "=", "a": V(name), "b": N(n)},
             "then": [{"op": "log", "text": "value %d;" % n}], "else": []} for n in range(12)]


def _told(out):
    return [int(n) for n in re.findall(r"value (\d+);", out)]


def _mode(name, vars_, shot, by=0, **kw):
    """A mode that logs its first variable's value at each hit of *shot* (any time), then changes it by *by*."""
    do = _tell(vars_[0]["name"])
    if by:
        do.append({"op": "change", "var": vars_[0]["name"], "by": N(by)})
    return TS.prog([{"hat": {"kind": "shot", "shot": shot, "when": "any"}, "do": do}], vars=vars_, name=name,
                   seconds=0, **kw)


def _shared(reset="game", **kw):
    return dict({"name": "drop_target_level", "reset": reset, "shared": True}, **kw)


# ============================================================================ the rule and the checks
def test_what_counts_as_a_start():
    assert [BV.start({"start": s}) for s in (3, "7", 0, -4, 2.0)] == [3, 7, 0, -4, 2]
    assert [BV.start(v) for v in ({}, {"start": None}, {"start": ""}, {"start": " "})] == [None] * 4
    assert not BV.given({"start": ""}) and BV.given({"start": 0})
    for bad in (2.5, "x", True, 3 * 10 ** 9, float("inf"), [1]):
        assert BV.start({"start": bad}) is None and BV.problem({"name": "n", "start": bad})


@pytest.mark.parametrize("M", [BM, J], ids=["stern", "jjp"])
def test_the_checker_says_a_start_is_no_whole_number(M):
    v = {"name": "level", "reset": "mode", "start": 2.5}
    p = dict(TS.prog([]), vars=[v]) if M is BM else {"vars": [v], "scripts": []}
    got = [x for x in M.problems(p) if "starts at" in x]
    assert len(got) == 1 and got[0].startswith("level starts at 2.5, which is not a whole number")
    v["start"] = 3
    assert not [x for x in M.problems(p) if "starts at" in x]


def test_the_start_survives_a_load_and_the_script_view():
    p = _mode("A", [_shared(start=3), {"name": "n", "reset": "ball", "start": -2}], "Left ramp")
    assert [v.get("start") for v in BM.normalize(p)["vars"]] == [3, -2]
    assert mode_script.from_script(mode_script.to_script(p))["vars"] == p["vars"]
    assert J.normalize({"vars": [{"name": "a", "start": 3}, {"name": "b"}, {"name": "c", "start": ""}]})["vars"] == [
        {"name": "a", "reset": "mode", "start": 3}, {"name": "b", "reset": "mode"}, {"name": "c", "reset": "mode"}]


def test_two_modes_that_start_a_shared_variable_differently_are_named(tmp_path, monkeypatch):
    progs = {"parent": _mode("PARENT", [_shared(start=3)], "Left ramp"),
             "child": _mode("CHILD", [_shared()], "Building"),
             "other": _mode("OTHER", [dict(_shared(start=5), name="Drop target level")], "Building")}
    monkeypatch.setattr(BM, "load", lambda _p, slug: BM.normalize(progs[slug]))
    clash = BM.start_clashes(str(tmp_path), list(progs), "parent", progs["parent"])
    assert clash == [(0, "drop_target_level starts at 3 here and at 5 in OTHER. They share one number, so give it a "
                         "start in only one of them.")]
    assert BM.start_clashes(str(tmp_path), list(progs), "child", progs["child"]) == []
    assert BM.start_clashes(str(tmp_path), ["parent", "child"], "parent", progs["parent"]) == []


# ============================================================================ Stern: the C, played
def test_a_program_without_a_start_makes_no_new_code():
    c = BM.to_c(_mode("A", [{"name": "n", "reset": "ball"}], "Left ramp"), "a")
    assert "pad_start_" not in c and "PAD-2266" not in c and "V[0][p] = 0;" in c


@pytest.mark.parametrize("order", [("parent", "child"), ("child", "parent")])
def test_the_parent_starts_it_and_the_child_never_undoes_it(tmp_path, order):
    modes = {"parent": _mode("PARENT", [_shared(start=3)], "Left ramp"),
             "child": _mode("CHILD", [_shared()], "Building", by=1)}
    out = TS.play_many(tmp_path, {k: modes[k] for k in order},
                       "shot", "Left ramp", "shot", "Building", "shot", "Building", "shot", "Left ramp",
                       "ball_end", "secs", 1, "shot", "Left ramp",                              # the next ball: kept
                       "game_over", "secs", 1, "new_game", "secs", 1, "shot", "Building", "shot", "Left ramp")
    assert _told(out) == [3, 3, 4, 5, 5, 3, 4], out


def test_a_shared_start_of_zero_is_a_start_and_none_anywhere_is_zero(tmp_path):
    out = TS.play_many(tmp_path, {"a": _mode("A", [_shared()], "Left ramp", by=2), "b": _mode("B", [_shared()], "Building")},
                       "shot", "Left ramp", "shot", "Building")
    assert _told(out)[-1] == 2
    c = BM.to_c(_mode("A", [_shared(start=0)], "Left ramp"), "a")
    assert "pad_start_drop_target_level[1] = 1;" in c


def test_each_reset_goes_back_to_the_start(tmp_path):
    out = TS.play(tmp_path, _mode("A", [{"name": "n", "reset": "ball", "start": 5}], "Left ramp", by=1),
                  "shot", "Left ramp", "shot", "Left ramp", "ball_end", "secs", 1, "shot", "Left ramp")
    assert _told(out) == [5, 6, 5]
    p = TS.prog([{"hat": {"kind": "shot", "shot": "Building", "when": "idle"}, "do": [{"op": "start_mode"}]},
                 {"hat": {"kind": "shot", "shot": "Left ramp", "when": "running"}, "do": [
                     {"op": "score", "points": K("n")}, {"op": "change", "var": "n", "by": N(1)}]}],
                vars=[{"name": "n", "reset": "mode", "start": 7}], seconds=5)
    out = TS.play(tmp_path, p, "shot", "Building", "shot", "Left ramp", "shot", "Left ramp", "secs", 12,
                  "shot", "Building", "shot", "Left ramp")
    assert _paid(out) == [7, 8, 7]


def test_a_start_is_not_a_change(tmp_path):
    p = _mode("A", [_shared(start=3)], "Left ramp", by=1)
    p["scripts"].append({"hat": {"kind": "var_changed", "var": "drop_target_level", "test": "any", "when": "any"},
                         "do": [{"op": "log", "text": "value 99;"}]})
    out = TS.play_many(tmp_path, {"b": _mode("B", [_shared()], "Building"), "a": p},
                       "secs", 2, "shot", "Left ramp", "secs", 1)
    assert _told(out) == [3, 99], out


def test_a_child_loaded_first_does_not_take_the_parents_start_for_a_change(tmp_path):
    child = _mode("CHILD", [_shared()], "Building", by=1)
    child["scripts"].append({"hat": {"kind": "var_changed", "var": "drop_target_level", "test": "any", "when": "any"},
                             "do": [{"op": "log", "text": "value 99;"}]})
    out = TS.play_many(tmp_path, {"child": child, "parent": _mode("PARENT", [_shared(start=3)], "Left ramp")},
                       "secs", 2, "shot", "Left ramp", "secs", 1, "shot", "Building", "secs", 1,
                       "game_over", "secs", 1, "new_game", "secs", 2, "shot", "Left ramp")
    assert _told(out) == [3, 3, 99, 3], out


def test_a_saved_variable_reads_its_start_until_one_is_kept(tmp_path):
    c = BM.to_c(_mode("A", [{"name": "chapter", "reset": "saved", "start": 4}, _shared("saved_all")], "Left ramp"), "a")
    assert "if (k == 0) return 4;" in c and "if (k == 1) return pad_start_drop_target_level[0];" in c
    assert "saved_start(k))" in c
    out = TS.play(tmp_path, _mode("A", [{"name": "chapter", "reset": "saved", "start": 4}], "Left ramp", by=1),
                  "shot", "Left ramp", "shot", "Left ramp", "game_over", "secs", 1, "new_game", "secs", 1,
                  "shot", "Left ramp")
    assert _told(out) == [4, 5, 6], out


def test_the_preview_starts_there_too():
    p = _mode("A", [{"name": "n", "reset": "ball", "start": 5}, {"name": "g", "reset": "game"}], "Left ramp", by=1)
    src = open(blocks_sim.__file__, encoding="utf-8").read()
    cls = getattr(blocks_sim, re.search(r"^class (\w*Sim\w*)", src, re.M).group(1))
    sim = cls(p)
    assert sim.vars == {"n": 5, "g": 0}


# ============================================================================ the other makers' runtimes
#: kept 5 pays and climbs; run 2 pays, climbs, and starts again with the mode
STORY = {"vars": [{"name": "kept", "reset": "kept", "start": 5}, {"name": "run", "reset": "mode", "start": 200}],
         "scripts": [{"hat": {"kind": "shot", "shot": "sw_a", "when": "running"},
                      "do": [{"op": "score", "points": V("kept")}, {"op": "score", "points": V("run")},
                             {"op": "change", "var": "kept", "by": N(1)}, {"op": "change", "var": "run", "by": N(100)}]}]}


def test_the_config_line_is_written_only_for_a_start():
    assert J.start_line(J.normalize(STORY)["vars"]) == ["bstart 5 200"]
    assert J.start_line([{"name": "a"}, {"name": "b", "start": 0}]) == []


HARNESS = T34.HARNESS[:T34.HARNESS.index("int main()")] + r'''
int main()
{
    const struct jm_mode *m = jm_mode_def;
    m->start(); m->shot("sw_a"); m->shot("sw_a");
    m->start(); m->shot("sw_a");                     // its next run: kept goes on, run starts again
    m->ball("game"); m->start(); m->shot("sw_a");    // a new game: both start again
    return 0;
}
'''


@pytest.mark.skipif(not shutil.which("g++") or sys.platform == "win32", reason="needs Linux g++")
def test_jjp_plays_the_starts(tmp_path):
    (tmp_path / "mode.cpp").write_text(J.to_cpp(STORY, "S", "s"))
    (tmp_path / "main.cpp").write_text(HARNESS)
    exe = str(tmp_path / "s")
    got = subprocess.run(["g++", "-std=c++20", "-Wall", "-Werror", "-I", str(T34.SDK), str(tmp_path / "mode.cpp"),
                          str(tmp_path / "main.cpp"), "-o", exe], capture_output=True, text=True)
    assert got.returncode == 0, got.stderr
    out = subprocess.run([exe], capture_output=True, text=True, check=True).stdout.split()
    assert [int(w) for w in out if w != "score"] == [5, 200, 6, 300, 7, 200, 5, 200]


BLK = "bvars 1 0\nbstart 5 -200\n"


def test_proc_starts_there_at_each_reset():
    pbk = _load("pbk2266", os.path.join(MODES, "proc", "padblocks_proc.py"))
    p = pbk.Program(BLK, "x")
    assert p.var == [5, -200]
    p.var = [9, 9]
    p.clear_game()
    assert p.var == [5, -200]
    assert pbk.Program("bvars 1 0\n", "x").var == [0, 0]


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _stand_in_blk(mk, label, tmp_path):
    """One mode: starts itself on a switch, plays STORY on the next, ends itself on the third."""
    port = mk.load_port(label)
    sw = list(port["switches"])[:3]
    prog = {"format": 1, "vars": STORY["vars"], "scripts": [
        {"hat": {"kind": "shot", "shot": sw[0], "when": "idle"}, "do": [{"op": "start_mode"}]},
        dict(STORY["scripts"][0], hat={"kind": "shot", "shot": sw[1], "when": "running"}),
        {"hat": {"kind": "shot", "shot": sw[2], "when": "running"}, "do": [{"op": "end_mode"}]}]}
    d = tmp_path / "modes"
    d.mkdir()
    (d / "1_s.mode").write_text("name = S\ntitle = S\nseconds = 0\npoints = 0\n")
    text = _load("spkblocks2266", os.path.join(MODES, "spkblocks.py")).blk_text(prog, port)
    assert "bstart 5 200" in text
    (d / "1_s.blk").write_text(text)
    return d, [sw[0], sw[1], sw[1], sw[2], sw[0], sw[1]]


#: 5+200, 6+300, then its second run 7+200
TOTAL = 5 + 200 + 6 + 300 + 7 + 200


@pytest.fixture(scope="module")
def mk():
    return _load("mkspk2266", os.path.join(MODES, "mkspkmodes.py"))


def test_unity_plays_the_starts(standin, mk, tmp_path):
    run, path, exe = standin
    d, sws = _stand_in_blk(mk, T39.UNITY[0], tmp_path)
    got = run("mono '%s' '%s' none %s" % (path(str(exe)), path(str(d)), " ".join("'%s'" % s for s in sws)))
    assert got.returncode == 0, got.stderr
    assert got.stdout.strip().endswith("score %d" % TOTAL), got.stdout


def test_godot_plays_the_starts(godot, mk, tmp_path):
    (run, path), proj = godot
    d, sws = _stand_in_blk(mk, T39.LOONEY[0], tmp_path)
    got = run(["--headless", "--path", path(str(proj)), "--script", path(os.path.join(T39.GODOT_DIR, "BlocksStandIn.gd")),
               "--", path(os.path.join(T39.GODOT_DIR, "pad_blocks.gd")), path(str(d)), "none"] + sws)
    assert got.returncode == 0, got.stdout + got.stderr
    assert got.stdout.strip().endswith("score %d" % TOTAL), got.stdout + got.stderr


def test_pinheck_plays_the_starts():
    """In the game's own program (Jetsons), emulated: the rebuilt runtime reads bstart."""
    pytest.importorskip("unicorn")
    P = _load("t2266_pinheck", os.path.join(HERE, "test_spooky_modes_pinheck.py"))
    ph = _load("t2266_ph", os.path.join(MODES, "pinheck", "pinheck.py"))
    mk = _load("t2266_mk", os.path.join(MODES, "mkspkmodes.py"))
    port = P.port.__wrapped__(mk) if hasattr(P.port, "__wrapped__") else mk.load_port("jetsons-V004")
    prog = {"format": 1, "vars": STORY["vars"], "scripts": [
        dict(STORY["scripts"][0], hat={"kind": "shot", "shot": "switch_0", "when": "running"}),
        {"hat": {"kind": "shot", "shot": "switch_10", "when": "running"}, "do": [{"op": "end_mode"}]}]}
    text = _load("spkblocks2266", os.path.join(MODES, "spkblocks.py")).blk_text(prog, port)
    assert "bstart 5 200" in text
    mode = dict(file="1_s.mode", name="S", title="S", start="switch_20", shots="switch_41", points="0", seconds="0",
                _blk=text)
    g = P._game(ph, port, [mode])
    g.new_ball()
    got = []
    for sw in (20, 0, 0, 10, 20, 0):
        was = g.score
        g.switch(sw)
        got.append(g.score - was)
    assert got == [0, 205, 306, 0, 0, 207], g.log


def test_the_variables_table_has_a_starts_at_column():
    """PAD-2269 made the variables a table: the start is a column of it, on JJP too."""
    with open(os.path.join(os.path.dirname(HERE), "pinball_decryptor", "webui", "static", "js", "tabs", "modes_blocks.js"),
              encoding="utf-8") as f:
        js = f.read()
    table = js[js.index("function VarTable("):js.index("// PAD-1404: its menus - a name")]
    assert '["start", "Starts at"' in table[:table.index("...(jjp ? []")]
    assert "delete d.vars[i].start" in table
