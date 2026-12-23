"""PAD-2267: AND, OR, XOR, AND NOT and shifts in a mode's Blocks, for keeping many targets as bits of one variable.

One table of sums is run by everything that works a blocks value out: the simulator, Stern's C, Jersey Jack's C++,
Pinball Brothers' and Spooky's interpreters (C, P-ROC Python, Unity C#, Godot and pinHeck's 32-bit C). Each is the
shipped text, compiled here (WSL's Ubuntu on Windows), and must give the same answers.
"""
import importlib.util
import json
import os
import re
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
from tools.mode_views import describe as D

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SPK = os.path.join(ROOT, "tools", "spooky_emu", "modes")


def _load(name, *p):
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, *p))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


PB = _load("pad_pbblocks_t2267", "tools", "pb_modes", "pbblocks.py")
PROC = _load("pad_proc_t2267", "tools", "spooky_emu", "modes", "proc", "padblocks_proc.py")

MIN, MAX = -(1 << 63), (1 << 63) - 1
#: a, operator, b, what it gives in 64 bits
TABLE = [
    (12, "&", 10, 8), (-1, "&", 6, 6), ((1 << 60) | 5, "&", 1 << 60, 1 << 60),
    (12, "|", 10, 14), (1 << 53, "|", 1, (1 << 53) + 1), (-8, "|", 3, -5),
    (12, "^", 10, 6), (12, "^", 12, 0), (-1, "^", 1, -2),
    (15, "&~", 4, 11), (11, "&~", 4, 11), (-1, "&~", 1, -2),
    (1, "<<", 0, 1), (1, "<<", 4, 16), (1, "<<", 62, 1 << 62), (1, "<<", 63, MIN), (3, "<<", 63, MIN),
    (1, "<<", 64, 0), (1, "<<", -1, 0), (-3, "<<", 2, -12), (MAX, "<<", 1, -2),
    (16, ">>", 4, 1), (-16, ">>", 2, -4), (-1, ">>", 63, -1), (MIN, ">>", 63, -1), (5, ">>", 64, 0), (-5, ">>", -1, 0),
    # / in whole numbers: a float loses the low bits of a number this big
    ((1 << 60) + 1, "/", 1, (1 << 60) + 1), (-((1 << 60) + 3), "/", 2, -((1 << 59) + 1)), (7, "/", -2, -3),
    (7, "/", 0, 0), (9, "/", -1, -9), (7, "+", 2, 9), (7, "-", 9, -2), (7, "*", -3, -21)]
#: the same where a number has 32 bits (pinHeck)
TABLE32 = [(a, op, b, w) for a, op, b, w in TABLE
           if op not in ("<<", ">>") and all(-(1 << 31) <= x < 1 << 31 for x in (a, b, w))] + [
    (1, "<<", 30, 1 << 30), (1, "<<", 31, -(1 << 31)), (1, "<<", 32, 0), (1, "<<", -1, 0), (-3, "<<", 2, -12),
    (-16, ">>", 2, -4), (-1, ">>", 31, -1), (5, ">>", 32, 0), (5, ">>", -1, 0)]
VAR = lambda n: {"k": "var", "name": n}         # noqa: E731
NUM = lambda v: {"k": "num", "v": v}            # noqa: E731
OP = lambda op, a, b: {"k": "op", "op": op, "a": a, "b": b}     # noqa: E731


def _prog(*blocks, names="xyz"):
    return {"name": "X", "seconds": 30, "vars": [{"name": n, "reset": "mode"} for n in names], "timers": [],
            "scripts": [{"hat": {"kind": "mode_start"}, "do": list(blocks)}]}


def _read(*p):
    with open(os.path.join(ROOT, *p), encoding="utf-8") as f:
        return f.read()


def _path(p):
    p = os.path.abspath(p).replace("\\", "/")
    return "/mnt/%s%s" % (p[0].lower(), p[2:]) if sys.platform == "win32" else p


def _sh(line):
    cmd = ["wsl", "-d", "Ubuntu", "-u", "root", "--", "bash", "-c", line] if sys.platform == "win32" else ["bash", "-c", line]
    return subprocess.run(cmd, capture_output=True, text=True, timeout=300, env=dict(os.environ, MSYS_NO_PATHCONV="1"))


def _need(*tools):
    if not shutil.which("wsl" if sys.platform == "win32" else "bash"):
        pytest.skip("no shell to compile in")
    try:
        missing = _sh(" && ".join("command -v " + t for t in tools)).returncode
    except Exception:
        missing = 1
    if missing:
        pytest.skip("not here: " + ", ".join(tools))


def _answers(got, table):
    assert got.returncode == 0, got.stdout + got.stderr
    said = [int(ln) for ln in got.stdout.split("\n") if re.match(r"^-?\d+\s*$", ln)]
    assert len(said) == len(table), got.stdout + got.stderr
    assert [(t, s) for t, s in zip(table, said) if t[3] != s] == []


def _lit(v):
    return "(-9223372036854775807LL-1)" if v == MIN else "%dLL" % v


def _c_main(table, call):
    return "int main(void)\n{\n%s\n    return 0;\n}\n" % "\n".join(
        '    printf("%%lld\\n", (long long)%s);' % call(op, _lit(a), _lit(b)) for a, op, b, _w in table)


def _run_c(tmp_path, code, table, cc="gcc", ext="c"):
    src = tmp_path / ("t." + ext)
    src.write_text("#include <stdio.h>\n" + code, encoding="utf-8")
    out = "/tmp/pad2267_%d_%s" % (os.getpid(), tmp_path.name)
    _answers(_sh("%s -O2 -fsanitize=undefined -fno-sanitize-recover=undefined -o %s '%s' && %s; r=$?; rm -f %s; exit $r"
                 % (cc, out, _path(str(src)), out, out)), table)


# ============================================================================ the same answers everywhere
@pytest.mark.parametrize("a,op,b,want", TABLE)
def test_the_simulator_and_the_proc_games(a, op, b, want):
    s = SIM.Sim(_prog({"op": "set", "var": "y", "value": NUM(0)}))
    s.start()
    s.vars["y"], s.vars["z"] = a, b
    assert s.val(OP(op, VAR("y"), VAR("z"))) == want
    assert PROC.arith(PB.ARITH.index(op), a, b) == want


def test_sterns_c(tmp_path):
    _need("gcc")
    code = BM.to_c(_prog(*[{"op": "set", "var": "x", "value": OP(op, VAR("y"), VAR("z"))} for op in BM.OPS]), "x")
    sums = re.findall(r"^\s*V\[0\]\[P\(\)\] = (.*;)$", code, re.M)[-len(BM.OPS):]
    helpers = "".join(re.findall(r"^(?:UNUSED )?static long long (?:div0|shl0|shr0)\(.*?^}\n", code, re.M | re.S))
    fns = "".join("static long long f%d(long long y, long long z) { return %s }\n"
                  % (i, s.replace("V[1][P()]", "y").replace("V[2][P()]", "z")) for i, s in enumerate(sums))
    ops = list(BM.OPS)
    _run_c(tmp_path, "#define UNUSED __attribute__((unused))\n" + helpers + fns
           + _c_main(TABLE, lambda op, a, b: "f%d(%s, %s)" % (ops.index(op), a, b)), TABLE)


def test_jersey_jacks_cpp(tmp_path):
    _need("g++")
    code = JB.to_cpp(_prog(*[{"op": "set", "var": "x", "value": OP(op, VAR("y"), VAR("z"))} for op in JB.ARITH]), "x")
    sums = re.findall(r"^\s*v0_x = (.*v1_y.*;)$", code, re.M)
    assert len(sums) == len(JB.ARITH)
    helpers = "\n".join(re.findall(r"^static long long jb_(?:div|shl|shr)\(.*$", code, re.M))
    fns = "".join("static long long f%d(long long v1_y, long long v2_z) { return %s }\n" % (i, s) for i, s in enumerate(sums))
    ops = list(JB.ARITH)
    _run_c(tmp_path, helpers + "\n" + fns + _c_main(TABLE, lambda op, a, b: "f%d(%s, %s)" % (ops.index(op), a, b)),
           TABLE, "g++", "cpp")


def test_pinball_brothers_interpreter(tmp_path):
    _need("gcc")
    body = re.search(r"case PBW_O: \{\n[^\n]*\n(.*?return 0;\n)    \}", _read("tools", "padvm", "pbblocks.h"), re.S).group(1)
    _run_c(tmp_path, "static long long f(int op, long long a, long long c)\n{\n%s}\n" % body
           + _c_main(TABLE, lambda op, a, b: "f(%d, %s, %s)" % (PB.ARITH.index(op), a, b)), TABLE)


def test_spookys_pinheck_interpreter_in_32_bits(tmp_path):
    _need("gcc")
    body = re.search(r"case V_O: \{\n[^\n]*\n(.*?return 0;\n)    \}",
                     _read("tools", "spooky_emu", "modes", "pinheck", "padblocks.c"), re.S).group(1)
    _run_c(tmp_path, "typedef unsigned int u32;\nstatic int f(int op, int a, int c)\n{\n%s}\n" % body
           + _c_main(TABLE32, lambda op, a, b: "f(%d, %s, %s)" % (PB.ARITH.index(op), a, b)), TABLE32)


def test_spookys_unity_interpreter(tmp_path):
    _need("mcs", "mono")
    body = re.search(r'case "o": \{\n[^\n]*\n(.*?return 0;\n)            \}',
                     _read("tools", "spooky_emu", "modes", "unity", "PadBlocks.cs"), re.S).group(1).replace("v.Op", "op")
    lit = lambda v: "long.MinValue" if v == MIN else "%dL" % v      # noqa: E731
    src = tmp_path / "t.cs"
    src.write_text("class T {\n static long F(int op, long a, long c) {\n%s }\n static void Main() {\n%s\n }\n}\n" % (
        body, "\n".join("  System.Console.WriteLine(F(%d, %s, %s));" % (PB.ARITH.index(op), lit(a), lit(b))
                        for a, op, b, _w in TABLE)), encoding="utf-8")
    exe = _path(str(tmp_path / "t.exe"))
    _answers(_sh("mcs -nologo -out:'%s' '%s' && mono '%s'" % (exe, _path(str(src)), exe)), TABLE)


def test_spookys_godot_interpreter(tmp_path):
    t2039 = _load("pad_t2039_for_2267", "tests", "test_pad2039_spooky_blocks.py")
    g = t2039._godot()
    if g is None:
        pytest.skip("no Godot 4 here")
    run, path = g
    body = re.search(r'(\t\tmatch int\(v\[1\]\):\n.*?\n)\t\treturn 0\n',
                     _read("tools", "spooky_emu", "modes", "godot", "pad_blocks.gd"), re.S).group(1)
    lit = lambda v: "(-%d - 1)" % MAX if v == MIN else str(v)       # noqa: E731
    (tmp_path / "project.godot").write_text("")
    (tmp_path / "t.gd").write_text(
        "extends SceneTree\n\nfunc f(v: Array, a: int, c: int) -> int:\n%s\treturn 0\n\nfunc _init():\n%s\tquit()\n" % (
            re.sub(r"^\t", "", body, flags=re.M),
            "".join('\tprint(f(["o", %d], %s, %s))\n' % (PB.ARITH.index(op), lit(a), lit(b)) for a, op, b, _w in TABLE)),
        encoding="utf-8", newline="\n")
    got = run(["--headless", "--path", path(str(tmp_path)), "--script", path(str(tmp_path / "t.gd"))])
    assert "ERROR" not in got.stdout + got.stderr, got.stdout + got.stderr
    _answers(got, TABLE)


# ============================================================================ the blocks themselves
HOWS = {"and": "&", "or": "|", "xor": "^", "clear": "&~", "shl": "<<", "shr": ">>"}


@pytest.mark.parametrize("how", HOWS)
def test_a_change_block_does_the_same_as_the_value(how):
    b = {"op": "change", "var": "x", "by": NUM(4), "how": how}
    assert BC.as_set(b) == OP(HOWS[how], VAR("x"), NUM(4)) and BC.problem(b, "It") == ""
    prog = _prog({"op": "set", "var": "x", "value": NUM(13)}, b)
    s = SIM.Sim(prog)
    s.start()
    assert s.vars["x"] == {"and": 4, "or": 13, "xor": 9, "clear": 9, "shl": 208, "shr": 0}[how]
    # the interpreters read it by its place in the list, which the first four must keep
    assert "set 0 o %d v 0 n 4" % PB.ARITH.index(HOWS[how]) in " ".join(PB.cfg_lines(prog, PM.load_port("queen-2.1G"), []))
    assert PB.ARITH[:4] == ("+", "-", "*", "/")


def test_a_drop_target_bank_in_one_variable():
    """Ben's case: each target's bit turned on, asked about, and turned off again."""
    asked = {"op": "if", "cond": {"k": "cmp", "op": "!=", "a": OP("&", VAR("x"), NUM(4)), "b": NUM(0)},
             "then": [{"op": "change", "var": "y", "by": NUM(1)}], "else": []}
    ch = lambda how, v: {"op": "change", "var": "x", "by": NUM(v), "how": how}      # noqa: E731
    prog = _prog(ch("or", 1), asked, ch("or", 4), asked, ch("or", 4), asked, ch("clear", 4), asked)
    s = SIM.Sim(prog)
    s.start()
    assert (s.vars["x"], s.vars["y"]) == (1, 2)
    assert not [p for p in BM.problems(prog) if "sum" in p or "changes a variable" in p]
    bad = _prog({"op": "set", "var": "x", "value": OP("**", VAR("x"), NUM(2))})
    assert any("no operator this version knows" in p for p in BM.problems(bad))


def test_a_mode_that_does_not_shift_gets_no_new_code():
    plain = _prog({"op": "set", "var": "x", "value": OP("/", VAR("y"), NUM(2))}, {"op": "change", "var": "x", "by": NUM(1)})
    assert "shl0" not in BM.to_c(plain, "x") and "shr0" not in BM.to_c(plain, "x")
    assert "jb_shl" not in JB.to_cpp(plain, "x") and "jb_shr" not in JB.to_cpp(plain, "x")
    # a shift only inside a Change, an If's branch: its helper is there
    deep = _prog({"op": "if", "cond": None, "then": [], "else": [{"op": "change", "var": "x", "by": NUM(1), "how": "shl"}]})
    for code, name in ((BM.to_c(deep, "x"), "shl0"), (JB.to_cpp(deep, "x"), "jb_shl")):
        assert "static long long %s(" % name in code and "= %s(" % name in code


def test_the_mode_script_reads_back_what_it_writes():
    values = [OP(op, VAR("y"), OP(op, VAR("z"), NUM(3))) for op in BM.OPS]
    prog = _prog(*[{"op": "set", "var": "x", "value": v} for v in values])
    text = MS.to_script(prog)
    assert "value=y & ~(z & ~3)" in text and "expr(" not in text and "raw(" not in text
    back = MS.from_script(text)
    back = back[0] if isinstance(back, tuple) else back
    assert [b["value"] for b in back["scripts"][0]["do"]] == values


def test_the_words_for_each():
    assert D.val(OP("&~", VAR("x"), NUM(4))) == "(x AND NOT 4)"
    say = lambda **how: D.SAY["change"](dict({"op": "change", "var": "x", "by": NUM(4)}, **how))       # noqa: E731
    assert [say(how=h) for h in HOWS] == ["Change x AND 4", "Change x OR 4", "Change x XOR 4", "Change x AND NOT 4",
                                          "Change x shift left 4", "Change x shift right 4"]
    assert say() == say(how="add") == "Add 4 to x" and say(how="sub") == "Take 4 from x"


def test_the_editor_offers_what_the_builders_know():
    js = _read("pinball_decryptor", "webui", "static", "js", "tabs", "modes_blocks.js")
    ops = re.search(r"const OPS = \[(.*?)\];", js, re.S).group(1)
    hows = re.search(r"const CHANGE_HOWS = \[(.*?)\];", js, re.S).group(1)
    assert re.findall(r'\["([^"]+)", "', ops) == list(BM.OPS) == list(JB.ARITH) == list(PB.ARITH)
    assert re.findall(r'\["([^"]+)", "', hows) == list(BC.HOWS)


# ---- "is true" / "is false" after a bit operator (Ben, on the reopened ticket)

def CMP(op, a, b):
    return {"k": "cmp", "op": op, "a": a, "b": b}


def test_a_check_of_bits_is_true_or_false(tmp_path):
    node = shutil.which("node")
    if not node:
        pytest.skip("no node")
    bit = OP("&", VAR("x"), NUM(4))
    cmps = [CMP("!=", bit, NUM(0)), CMP("=", bit, NUM(0)), CMP("=", bit, NUM(4)), CMP("!=", VAR("x"), NUM(0)),
            CMP("!=", OP("+", VAR("x"), NUM(4)), NUM(0)), CMP("!=", bit, None), CMP(">", bit, NUM(0)), CMP("=", None, NUM(0))]
    views = os.path.join(ROOT, "pinball_decryptor", "webui", "static", "js", "tabs", "modes_views.js")
    shutil.copy(views, str(tmp_path / "views.mjs"))
    (tmp_path / "t.mjs").write_text(
        'import { bitTruth, pickTruth, condWords } from "./views.mjs";\n'
        "const cmps = %s;\n"
        "const pick = (i, ...vs) => vs.reduce(pickTruth, cmps[i]);\n"
        "console.log(JSON.stringify({ truth: cmps.map(bitTruth), words: cmps.slice(0, 5).map(condWords),\n"
        "  typed: pick(2, 'true'), no: pick(2, 'false'), back: pick(0, '='), more: pick(0, '>='), open: pick(5, 'true'),\n"
        "  kept: pick(6, '!='), was: cmps[2] }));\n" % json.dumps(cmps), encoding="utf-8")
    run = subprocess.run([node, str(tmp_path / "t.mjs")], capture_output=True, text=True, encoding="utf-8")
    assert run.returncode == 0, run.stderr
    got = json.loads(run.stdout)
    assert got["truth"] == ["true", "false"] + [None] * 6
    assert got["words"] == ["(x AND 4) is true", "(x AND 4) is false", "(x AND 4) = 4", "x ≠ 0", "(x + 4) ≠ 0"]
    assert [D.cond(c) for c in cmps[:4]] == got["words"][:4]                     # the rules sheet says the same
    # picked, it is a plain compare with 0, which every maker's runtime knows already
    assert got["typed"] == got["open"] == cmps[0] and got["no"] == cmps[1]
    # a number again: = starts at the bits checked, and no other pick touches the number
    assert got["back"] == cmps[2] and got["more"] == CMP(">=", bit, NUM(0)) and got["kept"] == cmps[0]
    assert got["was"] == cmps[2]


def test_is_true_and_bens_equals_the_bit_agree():
    """(x AND bit) = bit, as Ben wrote it, and "is true" are the same check for one bit; a mask is true with any bit."""
    def runs(cond, x):
        prog = _prog({"op": "set", "var": "x", "value": NUM(x)},
                     {"op": "if", "cond": cond, "then": [{"op": "set", "var": "y", "value": NUM(1)}],
                      "else": [{"op": "set", "var": "y", "value": NUM(0)}]})
        s = SIM.Sim(prog)
        s.start()
        return s.vars["y"]
    for x in range(8):
        for bit in (1, 2, 4):
            mask = OP("&", VAR("x"), NUM(bit))
            want = 1 if x & bit else 0
            assert runs(CMP("=", mask, NUM(bit)), x) == runs(CMP("!=", mask, NUM(0)), x) == want
            assert runs(CMP("=", mask, NUM(0)), x) == 1 - want
        assert runs(CMP("!=", OP("&", VAR("x"), NUM(3)), NUM(0)), x) == (1 if x & 3 else 0)


def test_the_check_and_the_change_block_name_each_operator_alike():
    """Ben took AND NOT to be missing from Change: it was there as "clear bits"."""
    js = _read("pinball_decryptor", "webui", "static", "js", "tabs", "modes_blocks.js")
    names = [dict(re.findall(r'\["([^"]+)", "([^"]+)"\]', re.search(r"const %s = \[(.*?)\];" % n, js, re.S).group(1)))
             for n in ("OPS", "CHANGE_HOWS")]
    for how, op in HOWS.items():
        assert names[1][how] == names[0][op]
    assert [names[1][h] for h in ("add", "sub", "mul", "div")] == ["plus", "minus", "multiply by", "divide by"]
    words = _read("pinball_decryptor", "webui", "static", "js", "tabs", "modes_views.js")
    said = dict(re.findall(r'(\w+): "([^"]+)"', re.search(r'case "change": return .*?\(\{(.*?)\}\)', words).group(1)))
    assert dict(said, add="plus") == names[1]
