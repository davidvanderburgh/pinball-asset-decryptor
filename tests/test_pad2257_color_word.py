"""PAD-2257: the battle's helper text names the player's color. {COLOR} in the message is swapped on the machine for the
color word of the picked fighter, or of the player's simplified color while the operator has the simplified colors on."""
import os
import re
import shutil
import subprocess
import sys

import pytest

from pinball_decryptor.plugins.stern import battle_build as bb
from pinball_decryptor.plugins.stern import split_battle as sb

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SDK = os.path.join(ROOT, "tools", "spike2_emu", "modes", "sdk")
PORTS = os.path.join(ROOT, "tools", "spike2_emu", "modes", "sdk", "ports")
TOKEN = "SHOOT FOR {COLOR} SHOTS"


def _cfg(**kw):
    port = open(os.path.join(PORTS, "godzilla_le-1.17.port"), encoding="utf-8").read()
    return sb.clean(dict(sb.defaults("godzilla_le", port), **kw)), bb.shot_masks(port)


def _lines(text, word):
    return re.findall(r"(?m)^%s (.*)$" % word, text)


def test_every_quick_color_has_its_own_name():
    for rgb, label in sb.PRESET_COLOURS:
        assert sb.colour_name(rgb) == label.upper()


@pytest.mark.parametrize("rgb, name", [
    ("#4c8cff", "SKY BLUE"), ("#800000", "RED"), ("#ff9090", "RED"), ("#30c060", "GREEN"), ("#ff0018", "RED"),
    ("#808080", "WHITE"), ("#000000", "WHITE"), ("#e0e0ff", "WHITE"), ("not a color", "WHITE")])
def test_other_colors_take_the_nearest_name(rgb, name):
    assert sb.colour_name(rgb) == name


def test_a_message_without_the_color_leaves_the_card_as_it_was():
    d, masks = _cfg(helper_on=True, helper=["SHOOT FOR GREEN SHOTS", ""], simple_on=True)
    before = sb.cfg_text(d, masks)
    assert not _lines(before, "cword") and not _lines(before, "simpleword")
    d = sb.set_path(sb.set_path(d, "fighters.0.0.color_word", "TEAL"), "simple_words.0", "NAVY")
    assert sb.cfg_text(d, masks) == before
    d, masks = _cfg(helper_on=False, helper=[TOKEN, ""])
    assert not _lines(sb.cfg_text(d, masks), "cword")


def test_the_words_reach_the_card():
    d, masks = _cfg(helper_on=True, helper=[TOKEN, ""])
    d = sb.set_path(d, "fighters.1.2.color_word", " Burnt |  orange ")
    d = sb.set_path(d, "fighters.0.1.color", "#ff00ff")
    text = sb.cfg_text(d, masks)
    words = dict(re.findall(r"(?m)^cword (\d+ \d+) (.+)$", text))
    assert len(words) == sum(len(s) for s in d["fighters"])
    assert words["2 3"] == "Burnt orange" and words["1 2"] == "MAGENTA"
    assert not _lines(text, "simpleword")                          # simplified colors are not on the card
    d = sb.set_path(sb.set_path(d, "simple_on", True), "simple_words.1", "CRIMSON")
    assert _lines(sb.cfg_text(d, masks), "simpleword") == ["1 SKY BLUE", "2 CRIMSON"]


def test_the_color_can_be_typed_in_any_case_or_the_british_way():
    d, masks = _cfg(helper_on=True, helper=["go {color} now", "HIT { Colour }"])
    assert _lines(sb.cfg_text(d, masks), "helper") == ["1 go {COLOR} now", "2 HIT {COLOR}"]


def test_a_word_is_kept_short():
    d, _m = _cfg()
    d = sb.set_path(d, "simple_words.0", "X" * 60)
    assert d["simple_words"] == ["X" * sb.COLOR_WORD_MAX, ""]


def test_the_page_gets_each_blank_words_name():
    port = open(os.path.join(PORTS, "godzilla_le-1.17.port"), encoding="utf-8").read()
    d = sb.clean(sb.defaults("godzilla_le", port))
    import tempfile
    with tempfile.TemporaryDirectory() as t:
        st = sb.page_state(t, "godzilla_le", port)
    assert st["simple_names"] == ["SKY BLUE", "RED"] and st["color_token"] == sb.COLOR_TOKEN
    assert [len(x) for x in st["color_names"]] == [len(x) for x in d["fighters"]]


HARNESS = r"""
#include <stdio.h>
#include <string.h>
struct fighter { char cword[68]; };
static struct { char helper[2][164]; char simple_word[2][68]; } cfg;
static struct { int simple; } b;
static struct fighter F[2];
static struct fighter *fig(int s) { return &F[s]; }
%s
int main(void)
{
    char t[HELPER_CAP], *g; unsigned cap; int i;
    #define SAY(cap) puts(helper_text(0, t, cap))
    strcpy(cfg.helper[0], "SHOOT FOR {COLOR} SHOTS"); strcpy(F[0].cword, "TEAL"); strcpy(cfg.simple_word[0], "NAVY");
    SAY(sizeof t); b.simple = 1; SAY(sizeof t); b.simple = 0;
    F[0].cword[0] = 0; SAY(sizeof t);
    strcpy(F[0].cword, "TEAL"); strcpy(cfg.helper[0], "{COLOR}{COLOR} {COLO {COLOR}"); SAY(sizeof t);
    strcpy(cfg.helper[0], "PLAIN"); SAY(sizeof t);
    cfg.helper[0][0] = 0; printf("[%%s]\n", helper_text(0, t, sizeof t));
    strcpy(cfg.helper[0], "A {COLOR}"); strcpy(F[0].cword, "\xc3\x89\xc3\x89\xc3\x89"); SAY(6); SAY(7);
    strcpy(cfg.helper[0], "A\xc3\x89\xc3\x89"); SAY(3); SAY(4);
    /* the longest a card can hold: 40 characters of 4 bytes, and every word 16 of them */
    for (g = cfg.helper[0], i = 0; i < 5; i++) g += sprintf(g, "{COLOR} ");
    for (i = 0; i < 16; i++) memcpy(F[0].cword + 4 * i, "\xf0\x9f\x98\x80", 5);
    printf("%%u\n", (unsigned)strlen(helper_text(0, t, sizeof t)));
    for (cap = 1; cap < 60; cap++) { memset(t, 'Z', sizeof t); helper_text(0, t, cap); if (strlen(t) >= cap || t[cap] != 'Z') puts("OVER"); }
    return 0;
}
"""


def test_the_machine_swaps_the_word_in(tmp_path):
    """The engine's own helper_text, compiled and run."""
    src = open(os.path.join(SDK, "battle_mode.c"), encoding="utf-8").read()
    a = src.index("#define HELPER_CAP")
    code = HARNESS % src[a:src.index("\n}\n", a) + 3]
    if sys.platform == "win32":
        if not shutil.which("wsl"):
            pytest.skip("no WSL")
        cc = subprocess.run(["wsl", "-e", "sh", "-c", "d=$(mktemp -d) && cat > $d/t.c && gcc -Wall -Werror -fsanitize=address "
                             "-o $d/t $d/t.c && $d/t; r=$?; rm -rf $d; exit $r"], input=code.encode(), capture_output=True)
    else:
        if not shutil.which("gcc"):
            pytest.skip("no gcc")
        (tmp_path / "t.c").write_text(code, encoding="utf-8")
        cc = subprocess.run(["sh", "-c", "gcc -Wall -Werror -o t t.c && ./t"], cwd=tmp_path, capture_output=True)
    if cc.returncode == 127 or b"gcc: not found" in cc.stderr:
        pytest.skip("no gcc")
    assert cc.returncode == 0, cc.stderr.decode(errors="replace")
    assert cc.stdout.decode("utf-8").splitlines() == [
        "SHOOT FOR TEAL SHOTS", "SHOOT FOR NAVY SHOTS", "SHOOT FOR SHOTS", "TEALTEAL {COLO TEAL", "PLAIN", "[]",
        "A \u00c9", "A \u00c9\u00c9", "A", "A\u00c9", str(5 * 64 + 4)]


def test_the_engine_reads_and_draws_the_words():
    src = open(os.path.join(SDK, "battle_mode.c"), encoding="utf-8").read()
    assert 's_eq(w, "cword")' in src and 's_eq(w, "simpleword")' in src
    draw = src[src.index("static void draw_helper("):]
    draw = draw[:draw.index("\n}\n")]
    assert "helper_text(s, t, sizeof t)" in draw and "fit(cfg.helper" not in draw
