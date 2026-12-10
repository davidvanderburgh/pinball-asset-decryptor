"""PAD-2019: the Custom Code section in a JJP game's operator SETTINGS menu.

Rows come from two places: a mode's `setting = key | Label | values | default | help` lines (or
the SDK's .settings list), and the stock-game rows the runtime itself adds ("Pause Timers in
Shooter Lane").  The checker (mkjjpmodes.parse_setting) and the runtime (jjpmodes.c cc_declare)
must read a row the same way, and every label and help line must fit the machine's menu."""
import importlib.util
import os
import re

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
RIG = os.path.join(os.path.dirname(HERE), "tools", "jjp_emu")
EXAMPLE = os.path.join(RIG, "modes", "settings_examples", "Godfather-v02.03")


def _load(name):
    spec = importlib.util.spec_from_file_location(name + "_pad2019", os.path.join(RIG, name + ".py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _src(*p):
    return open(os.path.join(RIG, *p), encoding="utf-8").read()


mm = _load("mkjjpmodes")


@pytest.mark.parametrize("line, values, default", [
    ("shots | Shots to Finish | 3-8 | 5 | Shots it takes.", ["3", "4", "5", "6", "7", "8"], 2),
    ("secs | Mode Time | 10-40 by 5 | 20", ["10", "15", "20", "25", "30", "35", "40"], 2),
    ("tilt | Tilt Offset | -2-2 | 0", ["-2", "-1", "0", "1", "2"], 2),
    ("bonus | Finish Bonus | Off, Small, Big | small | Points for finishing it.", ["Off", "Small", "Big"], 1),
    ("lane | Pause | Off, On", ["Off", "On"], 0),            # no default: the first value
])
def test_a_setting_row_reads_its_values_and_default(line, values, default):
    problem, row = mm.parse_setting(line)
    assert problem is None
    assert row["values"] == values and row["default"] == default


@pytest.mark.parametrize("line, words", [
    ("x | Y | 1", "2 to"),                                   # one value is not a choice
    ("x | Y", "key | Label"),
    ("Bad-Key | Y | Off, On", "key"),
    ("x | Y | Off, On | Maybe", "default"),
    ("x | " + "L" * 33 + " | Off, On", "label"),
    ("x | Y | Off, On | Off | " + "h" * 64, "help"),
    ("x | Y | 1-100", "range"),                              # more values than the menu takes
])
def test_a_bad_setting_row_says_what_is_wrong(line, words):
    problem, row = mm.parse_setting(line)
    assert row is None and words in problem


def test_setting_is_a_mode_key_the_runtime_reads_and_may_repeat():
    assert "setting" in mm.KEYS and mm.REPEATABLE["setting"] >= 8
    body = _src("jjpmodes.c")
    kv = body[body.index("static void apply_kv("):body.index("static int load_file(")]
    assert '!strcmp(k, "setting")' in kv


def _stock_calls():
    """The runtime's cc_stock_row(key, label, values, default, help) calls in cc_stock, as tuples."""
    src = _src("jjpmodes.c")
    body = src[src.index("static void cc_stock(void)"):]
    body = body[:body.index("\n}")]
    return [tuple(re.findall(r'"((?:[^"\\]|\\.)*)"', call)) for call in re.findall(r"cc_stock_row\((.*?)\);", body, re.S)]


def test_the_stock_rows_are_the_checkers_word_for_word():
    assert _stock_calls() == list(mm.STOCK_SETTINGS)


def test_the_stock_rows_fit_the_menu_and_start_off():
    assert mm.STOCK_SETTINGS
    for key, label, vals, default, help_ in mm.STOCK_SETTINGS:
        for d in [v.strip() for v in vals.split(",")]:          # whatever default the card picks
            problem, row = mm.parse_setting(" | ".join((key, label, vals, d, mm.stock_help(help_, d))))
            assert problem is None, problem
            assert len(row["help"]) <= 63 and len(row["label"]) <= 32
        assert default == "Off" and vals.split(",")[0] == "Off"     # the stock game as shipped
    lane = [r for r in mm.STOCK_SETTINGS if r[0] == "lanepause"][0]
    assert mm.stock_help(lane[4], lane[3]).endswith("Off by default.")


def test_the_runtime_limits_match_the_checker():
    src = _src("jjpmodes.c")
    for name, py in (("CC_HELP_MAX", mm.SETTING_HELP_MAX), ("CC_LABEL_MAX", mm.SETTING_LABEL_MAX),
                     ("CC_VALS", mm.SETTING_VALUES_MAX)):
        assert re.search(r"#define %s\s+%d\b" % (name, py), src), name


def test_the_sdk_declares_rows_and_reads_them():
    h = _src("modes", "sdk", "jjp_mode.h")
    assert int(re.search(r"#define JM_API (\d+) ", h).group(1)) >= 12     # PAD-2029 made it 13
    assert re.search(r"long long jm_setting\(const char \*key\);", h)
    struct = h[h.index("struct jm_mode {"):h.index("\n};", h.index("struct jm_mode {"))]
    assert "const char *const *settings;" in struct
    assert struct.index("game_mode") < struct.index("settings")          # grown at its end
    src = _src("jjpmodes.c")
    assert "JMAPI long long jm_setting(const char *key)" in src
    assert "m->cm->api >= 12 && m->cm->settings" in src                   # older libraries never read it


def test_the_example_mode_passes_the_checker_with_good_rows():
    modes, problems = mm.check_modes(EXAMPLE)
    assert [m["file"] for m in modes] == ["4_settings.mode"]
    assert not [p for p in problems if "not built yet" not in p], problems     # Check builds the .cpp
    lines = [l.split("=", 1)[1].strip() for l in open(os.path.join(EXAMPLE, "4_settings.mode"), encoding="utf-8")
             if l.strip().startswith("setting")]
    cpp = open(os.path.join(EXAMPLE, "settings_demo.cpp"), encoding="utf-8").read()
    lines += re.findall(r'"([a-z_]+ \|[^"]+)"', cpp)
    assert len(lines) == 3
    for line in lines:
        problem, row = mm.parse_setting(line)
        assert problem is None, (line, problem)
        assert "by default" in row["help"]
