"""PAD-2413: the log block writes text or data. Data is a value or a condition, and the line reads "name = its state".

The text form's output is what it always was. The interpreters (P-ROC, Unity, Godot) are held to the data lines by the
Spooky proof modes too (tools/mode_views/log_case.py, played in test_pad2039_spooky_blocks.py)."""

import copy
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys

import pytest

from pinball_decryptor.core import block_words as BWD
from pinball_decryptor.plugins.jjp import block_modes as JB
from pinball_decryptor.plugins.stern import block_modes as BM
from pinball_decryptor.plugins.stern import mode_script as MS
from tools.mode_views import describe as D
from tools.mode_views import log_case as LC

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JS = os.path.join(ROOT, "pinball_decryptor", "webui", "static", "js")


def _load(name, *p):
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, *p))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


PB = _load("pad_pbblocks_t2413", "tools", "pb_modes", "pbblocks.py")
VAR = {"k": "var", "name": "shots"}
SUM = {"k": "op", "op": "+", "a": VAR, "b": {"k": "num", "v": 2}}
MORE = {"k": "cmp", "op": ">=", "a": VAR, "b": {"k": "num", "v": 3}}


def data(value, text=""):
    return {"op": "log", "what": "data", "text": text, "value": value}


def prog(*blocks):
    return {"name": "X", "seconds": 30, "vars": [{"name": "shots", "reset": "mode"}], "timers": [],
            "scripts": [{"hat": {"kind": "mode_start"}, "do": list(blocks)}]}


def _read(*p):
    with open(os.path.join(ROOT, *p), encoding="utf-8") as f:
        return f.read()


# ---- Stern
def test_sterns_text_line_is_unchanged():
    code = BM.to_c(prog({"op": "log", "text": 'mode "started" 5%'}), "x")
    assert 'pm_log("%s", "mode \\"started\\" 5%");' in code
    assert " = %" not in "".join(ln for ln in code.split("\n") if "mode \\\"" in ln)


@pytest.mark.parametrize("value,text,line", [
    (VAR, "", 'pm_log("%s = %lld", "shots", (long long)('),
    (VAR, '5% "a"', 'pm_log("%s = %lld", "5% \\"a\\"", (long long)('),
    (SUM, "", 'pm_log("%s = %lld", "(shots + 2)", (long long)('),
    (MORE, "", 'pm_log("%s = %s", "shots >= 3", ('),
    ({"k": "running"}, "live", 'pm_log("%s = %s", "live", (')])
def test_sterns_and_jersey_jacks_data_line(value, text, line):
    p = prog(data(value, text))
    assert line in BM.to_c(p, "x")
    out = "\n".join(_jjp(p))
    assert line.replace("pm_log", "jm_log") in out


def _jjp(p):
    return [ln for ln in JB.to_cpp(p, "x").splitlines() if "jm_log(" in ln]


def test_data_with_nothing_picked_is_a_problem():
    for bad in (None, {}, {"k": "no_such"}):
        assert any("no data is picked" in x for x in BM.problems(prog(data(bad)))), bad
    assert any("no data is picked" in x for x in JB.problems(prog(data(None))))
    for ok in (VAR, SUM, MORE):
        assert not [x for x in BM.problems(prog(data(ok))) if "log" in x]


def test_an_unknown_variable_and_an_empty_slot_inside_are_problems():
    gone = BM.problems(prog(data({"k": "var", "name": "gone"})))
    assert any("a variable that is not there" in x for x in gone), gone
    assert len(BM.problems(prog(data(dict(SUM, b=None))))) > len(BM.problems(prog(data(SUM))))


# ---- Pinball Brothers and Spooky
def test_the_line_the_interpreters_read():
    def line(b):
        c = PB._Cfg.__new__(PB._Cfg)
        c.J, c.var, c.port, c.nm = PB.jb(), {"shots": 0}, {}, None
        return c.stmt(b)
    assert line({"op": "log", "text": "a b"}) == "log 'a%20b"
    assert line(data(VAR)) == "logn 'shots v 0"
    assert line(data(SUM, "n")) == "logn 'n o 0 v 0 n 2"
    got = line(data(MORE, "y" * 60))
    assert got == "if cmp 4 v 0 n 3 1 log '%s%%20=%%20yes 1 log '%s%%20=%%20no" % ("y" * 54, "y" * 54)
    assert PB.WORDS[PB.WORDS.index("endn") + 1] == "logn"      # its number stays: later words go after it


def test_every_interpreter_knows_the_word():
    unity = _read("tools", "spooky_emu", "modes", "unity", "PadBlocks.cs")
    assert 'case "logn": h.Log(' in unity and 'case "logn": s.T' in unity
    assert _read("tools", "spooky_emu", "modes", "godot", "pad_blocks.gd").count('"logn"') == 3   # list, reader, runner
    assert _read("tools", "spooky_emu", "modes", "pinheck", "padblocks.c").count("S_LOGN") == 3
    assert "case PBW_LOGN: {" in _read("tools", "padvm", "pbblocks.h")
    for title in os.listdir(os.path.join(ROOT, "tools", "spooky_emu", "modes", "unity", "prebuilt")):
        dll = os.path.join(ROOT, "tools", "spooky_emu", "modes", "unity", "prebuilt", title, "PadModes.dll")
        if os.path.isfile(dll):
            with open(dll, "rb") as f:
                assert "logn".encode("utf-16-le") in f.read(), title


# ---- the views and the script
def test_the_script_view_reads_back_what_it_writes():
    p = prog(data(VAR), data(SUM, "sum"), data(MORE, "enough"), data({"k": "running"}), data(None),
             {"op": "log", "text": "plain"})
    text = MS.to_script(copy.deepcopy(p))
    assert "block(" not in text, text
    assert MS.from_script(text)["scripts"] == p["scripts"], text


def test_the_words_for_it():
    say = next(v["log"] for v in vars(D).values() if isinstance(v, dict) and callable(v.get("log")))
    assert say({"op": "log", "text": "hi"}) == "Log “hi”"
    assert "shots" in say(data(VAR)) and "“n”" in say(data(MORE, "n"))


def test_the_machines_words_are_the_editors(tmp_path):
    """core/block_words.py against modes_views.js, for every value and condition the two makers' blocks have."""
    node = shutil.which("node")
    if not node:
        pytest.skip("no node here")
    kinds = [dict({"k": k}, **more) for k, more in (
        ("num", {"v": 5}), ("var", {"name": "x"}), ("hits", {"shot": "Ramp"}), ("mode_hits", {"shot": "Ramp"}),
        ("timer_left", {"timer": "t"}), ("menu_pick", {"menu": "m"}), ("combo_steps", {"combo": "c"}),
        ("setting", {"key": "s"}), ("played", {"mode": "p"}), ("lamp_fitted", {"lamp": "l"}),
        ("video_result", {}), ("video_result", {"what": "score"}), ("video_result", {"what": "phase_won", "phase": 2, "video": "v"}),
        ("op", {"op": "+", "a": VAR, "b": {"k": "num", "v": 2}}), ("cmp", {"op": "<", "a": VAR, "b": SUM}),
        ("and", {"a": MORE, "b": {"k": "lit"}}), ("or", {"a": MORE, "b": {"k": "lit"}}), ("not", {"a": MORE}))]
    kinds += [{"k": k} for k in sorted(set(BM.NUM_KINDS + BM.BOOL_KINDS + JB.VALUES + JB.CONDS) - {e["k"] for e in kinds})]
    src = _read("pinball_decryptor", "webui", "static", "js", "tabs", "modes_views.js")
    start, end = src.index("export function valWords"), src.index("const blinkWords")
    sym = re.search(r"^(?:export )?const SYM = .*?;\n", src, re.S | re.M).group(0)
    big = re.search(r"^(?:export )?const big = .*?;\n", src, re.S | re.M).group(0)
    (tmp_path / "w.mjs").write_text(sym + big + src[start:end] + "\nconst k = %s;\nconsole.log(JSON.stringify(k.map(valWords)));\n"
                                    % json.dumps(kinds), encoding="utf-8")
    got = subprocess.run([node, str(tmp_path / "w.mjs")], capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert got.returncode == 0, got.stderr
    plain = str.maketrans({"≥": ">=", "≤": "<=", "≠": "!=", "×": "*", "÷": "/", "−": "-"})
    for e, js in zip(kinds, json.loads(got.stdout)):
        py = BWD.value_words(e)
        assert "?" not in py and py.isascii(), e
        assert js.translate(plain) == py, e


def test_the_shared_proof_lines():
    assert len(LC.blocks("v")) == len(LC.expect("v"))


def test_pinball_brothers_reader_writes_the_lines(tmp_path):
    """The runtime's own source (padvm_pbio.c), its start script run on a variable at 1."""
    if not sys.platform.startswith("linux") or not shutil.which("gcc"):
        pytest.skip("needs gcc on Linux")
    c = PB._Cfg.__new__(PB._Cfg)
    c.J, c.var, c.port, c.nm = PB.jb(), {"shots": 0}, {}, None
    line = "start %d " % len(LC.blocks("shots")) + " ".join(c.stmt(b) for b in LC.blocks("shots"))
    (tmp_path / "t.c").write_text(
        '#include "padvm_pbio.c"\nint main(void)\n{\n    role = 1;\n    snprintf(PM.m[0].title, sizeof PM.m[0].title, "T");\n'
        '    pb_cfg(&PM.m[0], "bvars", "0");\n    pb_cfg(&PM.m[0], "bs", %s);\n    PM.m[0].on = 1;\n'
        "    PM.m[0].b->var[0] = 1;\n    pb_run(0, 0);\n    return 0;\n}\n" % json.dumps(line), encoding="utf-8")
    exe = str(tmp_path / "t")
    got = subprocess.run(["gcc", "-std=gnu11", "-O1", "-w", "-I", os.path.join(ROOT, "tools", "padvm"),
                          "-I", os.path.join(ROOT, "pinball_decryptor", "core", "video_mode", "engine"), "-o", exe, str(tmp_path / "t.c"),
                          "-Wl,--unresolved-symbols=ignore-all", "-lpthread", "-ldl", "-lm"], capture_output=True, text=True, timeout=120)
    assert got.returncode == 0, got.stderr[-2000:]
    ran = subprocess.run([exe], capture_output=True, text=True, timeout=30)
    assert ran.returncode == 0, ran.stderr
    assert [s.split("modes: T ", 1)[-1] for s in ran.stderr.splitlines()] == list(LC.expect("shots"))
