"""PAD-2130: a handicap for each player and a difficulty for every player, for our custom modes.

David (Phase 2 parity): Stern's per-player handicap and GAME DIFFICULTY presets (plugins/stern/handicap.py) on JJP,
Spooky and Pinball Brothers. On JJP they are rows on CUSTOM CODE (tools/jjp_emu/jjpmodes.c hc_rows), asked for by
title.cfg `handicap` / `difficulty`; each start of one of our modes scales its seconds, ball saves and shots for the
player up (hc_apply). mkjjpmodes.level_scale is the reference every runtime agrees with; here the runtime's
tables, rows and arithmetic are pinned to it, and the Service menu tab and the Modes editor to the runtime.
"""
import os
import re
import shutil
import subprocess

import pytest

from pinball_decryptor.plugins.jjp import custom_modes as CM
from pinball_decryptor.plugins.jjp import service_menu as SM
from pinball_decryptor.plugins.stern import handicap as STERN

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
mm = CM.mk()


def _c():
    with open(os.path.join(ROOT, "tools", "jjp_emu", "jjpmodes.c"), encoding="utf-8", errors="replace") as f:
        return f.read().replace("\r\n", "\n")


# ---------------------------------------------------------------- the title.cfg keys
@pytest.mark.parametrize("v, want", [
    ("", (False, [0, 0, 0, 0])), ("off", (False, [0, 0, 0, 0])), ("on", (True, [0, 0, 0, 0])),
    ("0 2 -1", (True, [0, 2, -1, 0])), ("+3,-3,0,1", (True, [3, -3, 0, 1])),
])
def test_handicap_values(v, want):
    assert mm.parse_handicap(v) == (None, want)


@pytest.mark.parametrize("v", ["4", "1 2 3 4 5", "easy", "-4"])
def test_handicap_bad(v):
    assert mm.check_value("handicap", v)


@pytest.mark.parametrize("v, want", [
    ("off", (False, 2)), ("on", (True, 2)), ("very_easy", (True, 0)), ("Extra Hard", (True, 4)), ("hard", (True, 3)),
])
def test_difficulty_values(v, want):
    assert mm.parse_difficulty(v) == (None, want)


def test_difficulty_bad():
    assert mm.check_value("difficulty", "brutal")


def test_keys_are_title_cfg_and_mode():
    assert mm.TITLE_KEYS["handicap"] == "handicap" and mm.TITLE_KEYS["difficulty"] == "difficulty"
    assert "handicap" not in mm.KEYS and "difficulty" not in mm.KEYS
    assert mm.KEYS["use_handicap"] == ("yes", "no")
    src = _c()
    assert '!strcmp(k, "handicap") || !strcmp(k, "difficulty")' in src or (
        '"handicap"' in src and "belongs in title.cfg" in src)
    assert '"use_handicap"' in src


# ---------------------------------------------------------------- the arithmetic
def test_difficulty_matches_stern():
    """Spike 2's GAME DIFFICULTY presets, Medium the file as written."""
    assert list(mm.DIFFICULTY_TIME) == [p or 100 for p in STERN.DIFF_TIMER_PCT]
    assert [200 - t for t in mm.DIFFICULTY_TIME] == [p or 100 for p in STERN.DIFF_COUNT_PCT]


@pytest.mark.parametrize("n, h, d, count, want", [
    (20, 0, 2, False, 20), (20, 2, 1, False, 26), (5, 2, 1, True, 4), (20, 3, 0, False, 33),
    (5, -3, 4, True, 8), (1, 3, 0, True, 1), (0, 3, 0, False, 0), (30, -3, 4, False, 16),
])
def test_level_scale(n, h, d, count, want):
    assert mm.level_scale(n, h, d, count) == want


def test_runtime_tables_match():
    src = _c()
    hc = re.search(r"HC_TIME\[7\] = \{([^}]*)\}", src).group(1)
    df = re.search(r"DF_TIME\[5\] = \{([^}]*)\}", src).group(1)
    names = re.search(r"DF_NAMES\[5\] = \{([^}]*)\}", src).group(1)
    assert [int(x) for x in hc.split(",")] == list(mm.HANDICAP_TIME)
    assert [int(x) for x in df.split(",")] == list(mm.DIFFICULTY_TIME)
    assert re.findall(r'"([^"]+)"', names) == list(mm.DIFFICULTY_NAMES)


def test_runtime_scale_matches_reference(tmp_path):
    """jjpmodes.c hc_scale, built on its own, gives level_scale's answer for every level, value and kind."""
    gcc = shutil.which("gcc")
    if not gcc:
        pytest.skip("no gcc here (runs under WSL)")
    src = _c()
    tables = "\n".join(re.findall(r"static (?:const )?int (?:HC_TIME|hc_time)\[7\] =.*?;", src)) + "\n"        # PAD-2496
    fn = re.search(r"static int hc_scale\(int n, int h, int d, int count\)\n\{.*?\n\}\n", src, re.S).group(0)
    prog = tmp_path / "s.c"
    prog.write_text("#include <stdio.h>\n" + tables + fn +
                    "int main(void){for(int n=0;n<=130;n++)for(int h=-3;h<=3;h++)for(int d=0;d<5;d++)"
                    "for(int c=0;c<2;c++)printf(\"%d\\n\",hc_scale(n,h,d,c));return 0;}\n")
    exe = tmp_path / "s"
    subprocess.run([gcc, "-O2", "-o", str(exe), str(prog)], check=True)
    got = subprocess.run([str(exe)], check=True, capture_output=True, text=True).stdout.split()
    want = [str(mm.level_scale(n, h, d, bool(c))) for n in range(131) for h in range(-3, 4)
            for d in range(5) for c in range(2)]
    assert got == want


def test_runtime_applies_it_at_every_start():
    src = _c()
    start = re.search(r"static void start_mode\(pm_t \*m[^)]*\)\n\{\n(.*?)\n", src, re.S)
    assert start and "hc_apply(m, hc_player());" in start.group(1)
    body = re.search(r"static void hc_levels\(pm_t \*m, int p\)\n\{.*?\n\}\n", src, re.S).group(0)
    for k in ("b_seconds", "b_complete", "b_ball_save", "b_mb_save", "no_clock", "hc_off", "120"):
        assert k in body, k


# ---------------------------------------------------------------- the rows
def test_rows_follow_title_cfg():
    assert mm.level_rows({}) == []
    rows = mm.level_rows({"handicap": "0 2", "difficulty": "hard"})
    assert [r["key"] for r in rows] == ["hcap1", "hcap2", "hcap3", "hcap4", "difficulty"]
    assert [r["default"] for r in rows] == ["0", "2", "0", "0", "Hard"]
    assert rows[1]["label"] == "Player 2 Handicap"
    assert rows[1]["help"] == "Player 2's custom modes: + easier, - harder. 2 by default."
    assert rows[4]["values"] == ["Very Easy", "Easy", "Medium", "Hard", "Extra Hard"]


def test_rows_fit_the_machine():
    for h in ("-3 -3 -3 -3", "3 3 3 3"):
        for d in mm.DIFFICULTY_KEYS:
            for r in mm.level_rows({"handicap": h, "difficulty": d}):
                assert len(r["help"]) <= mm.SETTING_HELP_MAX, r["help"]
                assert len(r["label"]) <= mm.SETTING_LABEL_MAX
                assert mm.parse_setting(SM.row_line(dict(r, values=", ".join(r["values"])
                                                         if r["key"] == "difficulty" else "-3-3")))[1]


def test_runtime_rows_match_reference():
    src = _c()
    assert "hcap%d | Player %d Handicap | -3-3 | %d | Player %d's custom modes: + easier, - harder. %d by default." in src
    assert ('"difficulty | Custom Mode Difficulty | Very Easy, Easy, Medium, Hard, Extra Hard | %s | "\n'
            '                 "Makes custom modes easier or harder. %s by default."') in src
    assert mm.HANDICAP_ROW[2] in src and mm.DIFFICULTY_ROW[2] in src


# ---------------------------------------------------------------- the app
@pytest.fixture
def gf(tmp_path, monkeypatch):
    monkeypatch.setenv("PAD_JJP_MODES_DIR", str(tmp_path / "jjp_modes"))
    return CM.title_dir("Godfather-v02.03")


def test_service_menu_page_shows_them(gf):
    label = "Godfather-v02.03"
    assert all(s["heading"] != SM.LEVEL_HEADING for s in SM.page(label)["sections"])
    cfg = dict(CM.read_title(label), handicap="1", difficulty="easy")
    CM.write_title(label, cfg)
    p = SM.page(label)
    heads = [s["heading"] for s in p["sections"]]
    assert heads[:2] == [SM.STOCK_HEADING, SM.LEVEL_HEADING]
    lv = p["sections"][1]["rows"]
    assert [r["default"] for r in lv] == ["1", "0", "0", "0", "Easy"]
    assert p["rows"] == sum(len(s["rows"]) for s in p["sections"]) <= p["max_rows"]


def test_editor_offers_them():
    for k in ("handicap", "difficulty"):
        assert k in CM.TITLE_FORM and CM.key_kind(k) == k and k in CM.LABELS
    assert any("use_handicap" in ks for _g, ks in CM.FORM_GROUPS)
    js = open(os.path.join(ROOT, "pinball_decryptor", "webui", "static", "js", "tabs", "modes_jjp.js"),
              encoding="utf-8").read()
    assert 'm.kind === "handicap"' in js and 'm.kind === "difficulty"' in js
