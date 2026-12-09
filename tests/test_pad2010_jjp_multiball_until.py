"""PAD-2010: a JJP multiball mode that plays on to the last ball (multiball_until = last_ball), and
jm_balls() (API 10) for its code: the balls in play now.

The runtime itself runs inside a JJP game; the rig run (Godfather 02.03) is its proof.  These tests hold
the parts around it together: the key in the checker and on the form, the end rule's gate in the
runtime, the call in the SDK header and the runtime, and the Blocks editor's "balls in play" value."""
import importlib.util
import os
import re
import sys

import pytest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RIG = os.path.join(HERE, "tools", "jjp_emu")


def _load(name):
    path = os.path.join(RIG, name + ".py")
    sys.path.insert(0, RIG)
    try:
        spec = importlib.util.spec_from_file_location(name + "_pad2010", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    finally:
        sys.path.remove(RIG)


def _src():
    return open(os.path.join(RIG, "jjpmodes.c"), encoding="utf-8").read()


def _write_mode(folder, name, text):
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, name), "w", encoding="utf-8") as f:
        f.write(text)


def test_the_checker_knows_the_key_and_its_two_values():
    mm = _load("mkjjpmodes")
    assert mm.KEYS["multiball_until"] == ("one_ball", "last_ball")
    assert mm.check_value(mm.KEYS["multiball_until"], "last_ball") is None
    assert mm.check_value(mm.KEYS["multiball_until"], "one_ball") is None
    assert mm.check_value(mm.KEYS["multiball_until"], "forever")


def test_the_checker_flags_the_key_without_a_multiball(tmp_path):
    mm = _load("mkjjpmodes")
    d = str(tmp_path / "modes")
    _write_mode(d, "1_a.mode", "name = A\nstart = switch_a\nmultiball_until = last_ball\n")
    _write_mode(d, "2_b.mode", "name = B\nstart = switch_b\nseconds = 0\nmultiball = 4 30\nmultiball_until = last_ball\n")
    _, problems = mm.check_modes(d)
    assert any("1_a.mode: multiball_until without a multiball line" in p for p in problems), problems
    assert not any("2_b.mode" in p and "multiball_until" in p for p in problems), problems


def test_the_form_shows_it_under_balls_with_its_default():
    sys.path.insert(0, HERE)
    try:
        from pinball_decryptor.plugins.jjp import custom_modes as CM
    finally:
        sys.path.remove(HERE)
    balls = dict(CM.FORM_GROUPS)["Balls"]
    assert balls.index("multiball_until") == balls.index("multiball_on") + 1
    assert CM.DEFAULTS["multiball_until"] == "one_ball"
    assert CM.LABELS["multiball_until"] == "Multiball mode ends at"


def test_the_runtime_ends_at_one_ball_only_without_last_ball():
    src = _src()
    assert '!strcmp(k, "multiball_until")' in src and '!strcmp(v, "last_ball")' in src
    rule = src[src.index("item 167's rule: one ball (or none) for 2 s"):]
    rule = rule[:rule.index("if (r && m->paused) lamps_release(m);")]
    # one ball left ends it only under one_ball; last_ball logs it (or the fault) once and plays on
    assert 'if (!m->mb_last) end_mode(m, m->mb_seen2 ? "one ball left" : "no second ball was served");' in rule
    assert "FAULT - no second ball was served; it plays on with one ball" in rule
    assert "it plays on to the last ball" in rule
    assert rule.count("end_mode(") == 1
    # every serve (a later jm_multiball too) arms the log again
    serve = src[src.index("static void serve_multiball(pm_t *m, const char *why)"):]
    assert "m->one_ball_logged = 0;" in serve[:serve.index("\n}\n")]
    # the ball's end still ends every mode
    assert 'end_mode(&pms[i], "ball end");' in src
    assert 'm->mb_last && !m->mb_balls' in src


def test_jm_balls_is_api_10_in_the_header_and_the_runtime():
    h = open(os.path.join(RIG, "modes", "sdk", "jjp_mode.h"), encoding="utf-8").read()
    api = int(re.search(r"^#define JM_API (\d+) ", h, re.M).group(1))      # 10 or later (PAD-2012 made it 11)
    assert api >= 10 and re.search(r"^int jm_balls\(void\);", h, re.M)
    src = _src()
    body = src[src.index("JMAPI int jm_balls(void)"):]
    body = body[:body.index("\n}\n")]
    assert "balls_in_play && in_game() ? balls_in_play() : 0" in body and "b > 0 ? b : 0" in body


def test_blocks_have_a_balls_in_play_value():
    sys.path.insert(0, HERE)
    try:
        from pinball_decryptor.plugins.jjp import block_modes as BM
    finally:
        sys.path.remove(HERE)
    prog = {"vars": [{"name": "mult", "reset": "mode"}], "scripts": [
        {"hat": {"kind": "any_shot"}, "do": [
            {"op": "set", "var": "mult", "value": {"k": "op", "op": "+", "a": {"k": "num", "v": 9},
                                                   "b": {"k": "balls"}}}]}]}
    assert BM.problems(prog) == []
    assert "jm_balls()" in BM.to_cpp(prog, "Wizard", "wizard")
    js = open(os.path.join(HERE, "pinball_decryptor", "webui", "static", "js", "tabs", "modes_blocks.js"),
              encoding="utf-8").read()
    jjp_values = js[js.index('{ k: "all_played" }') - 200:js.index('{ k: "all_played" }') + 80]
    assert '{ k: "balls" }' in jjp_values and 'balls: "balls in play"' in js


def test_the_mode_docs_carry_the_key_and_the_call():
    md = open(os.path.join(RIG, "MODES.md"), encoding="utf-8").read()
    assert "| `multiball_until` | `one_ball` |" in md and "`jm_balls()` (API 10, PAD-2010" in md


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))
