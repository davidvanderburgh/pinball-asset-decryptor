"""PAD-2235: the Change block adds, takes away, multiplies or divides (its new ``how``).

Ben (Discord) asked for a pick in place of the bare "by": add, subtract, multiply or divide, dividing dropping any
fraction. A Change block without ``how`` adds, as before, and builds exactly what it built before. One that does not
add is built as a Set of the variable to ``var <op> by`` with each maker's own arithmetic value (Stern Spike 2 and
its simulator, Jersey Jack, and the padvm runtime of Spooky and Pinball Brothers), whose ``/`` drops the fraction
toward zero and gives 0 for a 0 divisor.
"""
import os
import shutil
import subprocess
import sys

import pytest

from pinball_decryptor.core import block_change as BC
from pinball_decryptor.plugins.jjp import block_modes as JB
from pinball_decryptor.plugins.pb import custom_modes as PM
from pinball_decryptor.plugins.stern import block_modes as BM
from pinball_decryptor.plugins.stern import blocks_sim as SIM
from pinball_decryptor.plugins.stern import mode_script as MS
from pinball_decryptor.plugins.stern import rules_sheet as RS

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools", "pb_modes"))
sys.path.insert(0, ROOT)
import pbblocks as PB  # noqa: E402
from tools.mode_views import describe as D  # noqa: E402

NUM = lambda v: {"k": "num", "v": v}          # noqa: E731


def _chg(how=None, by=2, var="x"):
    b = {"op": "change", "var": var, "by": NUM(by)}
    if how:
        b["how"] = how
    return b


def _prog(*blocks, start=7):
    return {"name": "X", "seconds": 30, "vars": [{"name": "x", "reset": "mode"}], "timers": [],
            "scripts": [{"hat": {"kind": "mode_start"},
                         "do": [{"op": "set", "var": "x", "value": NUM(start)}] + list(blocks)}]}


def _sim(prog):
    s = SIM.Sim(prog)
    s.start()
    return s.vars["x"]


@pytest.mark.parametrize("start,how,by,want", [
    (7, None, 2, 9), (7, "add", 2, 9), (7, "sub", 2, 5), (7, "mul", 3, 21),
    (7, "div", 2, 3), (-7, "div", 2, -3), (7, "div", 0, 0), (7, "sub", -2, 9)])
def test_the_simulator_adds_takes_away_multiplies_and_divides_dropping_the_fraction(start, how, by, want):
    assert _sim(_prog(_chg(how, by), start=start)) == want


def test_as_set_is_none_for_add_and_var_op_by_otherwise():
    assert BC.as_set(_chg()) is None and BC.as_set(_chg("add")) is None
    assert BC.as_set(_chg("div", 4)) == {"k": "op", "op": "/", "a": {"k": "var", "name": "x"}, "b": NUM(4)}
    assert [BC.OPS[h] for h in ("sub", "mul", "div")] == ["-", "*", "/"]


def _lines(code):
    return [ln.strip() for ln in code.splitlines()]


def test_stern_c_for_add_is_unchanged_and_the_others_set_the_variable():
    add = BM.to_c(_prog(_chg()), "x")
    assert add == BM.to_c(_prog(_chg("add")), "x")           # a missing how and "add" build the same
    assert "V[0][P()] += (2LL);" in _lines(add)
    for how, line in (("sub", "V[0][P()] = (V[0][P()] - (2LL));"), ("mul", "V[0][P()] = (V[0][P()] * (2LL));"),
                      ("div", "V[0][P()] = div0(V[0][P()], (2LL));")):
        code = _lines(BM.to_c(_prog(_chg(how)), "x"))
        assert line in code and "V[0][P()] += (2LL);" not in code


def test_jjp_cpp_follows_the_same_rule():
    add = JB.to_cpp(_prog(_chg()), "x")
    assert "+= " in add and add == JB.to_cpp(_prog(_chg("add")), "x")
    div = JB.to_cpp(_prog(_chg("div")), "x")
    assert "static long long jb_div" in div and "jb_div(v" in div and div.count("+= ") == add.count("+= ") - 1
    assert " - " in JB.to_cpp(_prog(_chg("sub")), "x") and " * " in JB.to_cpp(_prog(_chg("mul")), "x")


def test_padvm_emitter_writes_a_set_with_the_arithmetic_value():
    port = PM.load_port("queen-2.1G")
    add = PB.cfg_lines(_prog(_chg()), port, [])
    div = PB.cfg_lines(_prog(_chg("div")), port, [])
    assert add == PB.cfg_lines(_prog(_chg("add")), port, [])
    assert any("chg " in ln for ln in add)
    assert not any("chg " in ln for ln in div)
    ops = {"sub": None, "mul": None, "div": None}
    for how in ops:
        ops[how] = " ".join(PB.cfg_lines(_prog(_chg(how)), port, []))
    assert "chg 0 n 2" in " ".join(add)
    # x = x <op> 2, the arithmetic value every padvm build already reads (pbblocks.h PBW_O)
    codes = {how: text.split("set 0 o ", 1)[1].split()[0] for how, text in ops.items()}
    assert all("set 0 o %s v 0 n 2" % codes[h] in ops[h] for h in ops) and len(set(codes.values())) == 3


def test_an_unknown_how_is_reported_by_stern_and_jjp():
    bad = _prog(_chg("pow"))
    assert any("in a way this version does not know" in p for p in BM.problems(bad))
    assert any("in a way this version does not know" in p for p in JB.problems(bad))
    for how in BC.HOWS:
        assert not any("does not know" in p for p in BM.problems(_prog(_chg(how))))
        assert not any("does not know" in p for p in JB.problems(_prog(_chg(how))))


def test_the_mode_script_carries_how_both_ways():
    prog = _prog(_chg("div"))
    text = MS.to_script(prog)
    assert 'how="div"' in text or "how='div'" in text
    back = MS.from_script(text)
    back = back[0] if isinstance(back, tuple) else back
    assert back["scripts"][0]["do"][1].get("how") == "div"


def test_describe_words_each_kind():
    words = D.STMTS["change"] if hasattr(D, "STMTS") else None
    if words is None:
        words = next(v for k, v in vars(D).items() if isinstance(v, dict) and "change" in v and callable(v["change"]))["change"]
    assert words(_chg()) == "Add 2 to x"
    assert words(_chg("sub")) == "Take 2 from x"
    assert words(_chg("mul")) == "Multiply x by 2"
    assert words(_chg("div")).startswith("Divide x by 2")


def test_the_rules_sheet_counts_only_adding_steps():
    src = open(RS.__file__, encoding="utf-8").read()
    assert '(b.get("how") or "add") == "add"' in src


def test_the_built_c_changes_the_variable_on_the_desk_harness(tmp_path):
    """The generated C, compiled with the real pad_mode.h and run on the desk harness (skips without an ELF gcc)."""
    from tests.test_stern_block_modes import play, scores
    x = {"k": "var", "name": "x"}
    step = lambda how, by: [_chg(how, by), {"op": "score", "points": {"k": "op", "op": "+", "a": x, "b": NUM(1000)}}]  # noqa: E731
    p = {"name": "X", "seconds": 30, "vars": [{"name": "x", "reset": "mode"}], "timers": [], "scripts": [
        {"hat": {"kind": "event", "event": "skill_shot", "when": "idle"}, "do": [{"op": "start_mode"}]},
        {"hat": {"kind": "mode_start"}, "do": [{"op": "set", "var": "x", "value": NUM(7)}]
         + step(None, 2) + step("div", 2) + step("mul", 3) + step("sub", 4) + step("div", -2) + step("div", 0)}]}
    out = play(tmp_path, p, "event", "skill_shot", "secs", 1)
    # 7+2=9, 9/2=4 (fraction dropped), 4*3=12, 12-4=8, 8/-2=-4, -4/0=0; each scored as x+1000
    assert scores(out) == [1009, 1004, 1012, 1008, 996, 1000]


@pytest.mark.skipif(not (sys.platform.startswith("linux") and shutil.which("g++")), reason="needs g++ (Linux)")
def test_the_jjp_cpp_of_every_kind_builds_with_build_code(tmp_path):
    from tests.test_pad2040_jjp_full_block_catalogue import SDK
    prog = _prog(_chg(), _chg("sub"), _chg("mul", 3), _chg("div"), _chg("div", 0))
    inside_if = _prog({"op": "if", "cond": {"k": "true"}, "then": [
        {"op": "set", "var": "x", "value": {"k": "op", "op": "/", "a": NUM(9), "b": NUM(2)}}]})
    assert "static long long jb_div" in JB.to_cpp(inside_if, "x")       # a divide in an If's then needs it too
    (tmp_path / "chg.cpp").write_text(JB.to_cpp(prog, "Change", "chg"))
    r = subprocess.run(["bash", os.path.join(SDK, "build_code.sh"), str(tmp_path / "chg.cpp")], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
