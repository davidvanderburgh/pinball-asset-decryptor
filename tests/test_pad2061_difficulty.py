"""PAD-2061: the game difficulty, one preset for every player (pad_mode_runtime.c's handicap section, `preset` lines;
plugins/stern/handicap.py's presets).

DoomWalrus666: a service menu row GAME DIFFICULTY (Very Easy, Easy, Medium, Hard, Extra Hard) that adjusts the game's
own settings, ball save too; the app works out each preset, the owner can set their own values, and a player's handicap
applies on top of the preset. The runtime's changes are lifted verbatim and run on the host."""
import json
import os

import pytest

from tests import test_spike2_mode_roster as R
from tests.test_pad1033_handicaps import GZ, RUNTIME, _gz_port

MAIN = r"""
#include <stdio.h>
#include <stdint.h>
@FNS@
int main(void)
{
    struct hand_change easy[4], lv[4];
    unsigned n = 0, m = 0, v;
    const char *ps[] = { "adj:94+4:0:15", "adj:168-1:0:4", "adj:195x60:4:30", 0 };
    const char *ls[] = { "adj:94+2:0:15", "adj:168-2:0:4", 0 };
    unsigned k;
    for (k = 0; ps[k]; k++) if (hand_change_parse(ps[k], &easy[n])) n++;
    for (k = 0; ls[k]; k++) if (hand_change_parse(ls[k], &lv[m])) m++;
    /* the preset alone: ball save 5 + 4, a battle 2 - 1, heat ray 20 x 60%, an adjustment it does not name as is */
    printf("p %u %u %u %u\n", diff_value(easy, n, 94, 5), diff_value(easy, n, 168, 2), diff_value(easy, n, 195, 20),
           diff_value(easy, n, 7, 33));
    /* a handicap on top: the level works on the preset's answer (9 + 2 = 11; 1 - 2 held to 0) */
    v = diff_value(easy, n, 94, 5);
    printf("h %u", diff_value(lv, m, 94, v));
    v = diff_value(easy, n, 168, 2);
    printf(" %u\n", diff_value(lv, m, 168, v));
    printf("none %u\n", diff_value(easy, 0, 94, 5));
    return 0;
}
"""


def _src():
    return RUNTIME.read_text(encoding="utf-8")


def test_a_preset_reads_and_a_handicap_goes_on_top(tmp_path):
    src = _src()
    fns = "\n".join([
        "struct hand_change { unsigned id, op, v, lo, hi; };",
        R._lift(src, "static int hexval(int c)"),
        R._lift(src, "static uint64_t number(const char **p, int *ok)"),
        R._lift(src, "static int str_starts(const char *s, const char *prefix)\n{"),
        R._lift(src, "static unsigned hand_value(unsigned own, unsigned op, unsigned v, unsigned lo, unsigned hi)"),
        R._lift(src, "static int hand_change_parse(const char *s, struct hand_change *c)"),
        R._lift(src, "static unsigned diff_value(const struct hand_change *c, unsigned n, unsigned id, unsigned own)"),
    ])
    out = R._host_run(tmp_path, MAIN.replace("@FNS@", fns)).splitlines()
    assert out == ["p 9 1 12 33", "h 11 0", "none 5"]


def test_the_runtime_answers_the_preset_first_and_only_in_a_game():
    src = _src()
    ans = R._lift(src, "static unsigned hand_adj_answer(unsigned id, unsigned own)\n{")
    assert ans.index("own = diff_answer(id, own);") < ans.index("if (!lv || !pm_in_game()) return own;")
    diff = R._lift(src, "static unsigned diff_answer(unsigned id, unsigned own)")
    assert "if (pr < 0 || !pm_in_game()) return own;" in diff
    pr = R._lift(src, "static int diff_preset(void)")
    assert "return v < DIFF_PRESETS ? (int)v : -1;" in pr                    # a stray value: the game's own
    line = R._lift(src, "static void hand_line(const char *s)")
    for word in ('"pick off"', '"difficulty "', '"preset "'):
        assert "str_starts(s, %s)" % word in line
    assert "setting_addr(hand.diff_setting)" in line                       # a MORE SETTINGS value too
    # the game difficulty alone: no pick, no flipper buttons needed
    assert "if (!hand.on || hand.nopick) return 0;" in R._lift(src, "static int hand_level_up(void)")
    assert "if (!hand.on || hand.nopick) return;" in R._lift(src, "static void hand_tick(void)\n{")
    arm = R._lift(src, "static void hand_arm(void)")
    assert "if (!hand.nopick && (!hand.left || !hand.right || !edge_arm(&why))) {" in arm
    assert "if (!changes && !hand.diff_setting)" in arm
    assert "!maps_has(hand.diff_setting, 4, MAP_R)" in arm


def _fx():
    from pinball_decryptor.plugins.stern import handicap as HC
    bs = HC.BALL_SAVE
    return {"cands": [[bs, 94, 0, 15], ["LIGHT_BATTLE_DIFFICULTY", 173, 0, 2]],
            "defaults": {"+3": {bs: ["+", 6], "LIGHT_BATTLE_DIFFICULTY": ["-", 2]}, "+2": {bs: ["+", 4]},
                         "+1": {bs: ["+", 2]}, "-1": {bs: ["-", 1]}, "-2": {bs: ["-", 2]},
                         "-3": {bs: ["-", 15], "LIGHT_BATTLE_DIFFICULTY": ["+", 2]}}}


def test_the_presets_are_the_levels_with_a_ball_save_kept():
    from pinball_decryptor.plugins.stern import handicap as HC
    assert HC.DIFF_NAMES == ("Very Easy", "Easy", "Medium", "Hard", "Extra Hard")
    assert HC.DIFF_DEFAULT == 3 and HC.DIFF_NAMES[HC.DIFF_DEFAULT - 1] == "Medium"
    pr = HC.presets_from(_fx())
    assert pr[2] == []                                                      # Medium: the game's own
    assert [(c[0], c[2], c[3]) for c in pr[0]] == [(HC.BALL_SAVE, "+", 6), ("LIGHT_BATTLE_DIFFICULTY", "-", 2)]
    assert [(c[0], c[2], c[3]) for c in pr[3]] == [(HC.BALL_SAVE, "-", 2)]
    # Extra Hard is level -3 but never takes the whole ball save away (that is one player's own choice)
    assert (HC.BALL_SAVE, "-", HC.DIFF_BALL_SAVE_CUT) in [(c[0], c[2], c[3]) for c in pr[4]]
    # the owner's own values: a number reads as is, "own" leaves the setting to the game
    pr = HC.presets_from(_fx(), {"easy": {HC.BALL_SAVE: 12}, "very_easy": {"LIGHT_BATTLE_DIFFICULTY": "own"}})
    assert [(c[0], c[2], c[3]) for c in pr[1]] == [(HC.BALL_SAVE, "=", 12)]
    assert [c[0] for c in pr[0]] == [HC.BALL_SAVE]
    assert HC.preset_line(1, pr[1]) == "preset 1 adj:94=12"
    grid = HC.diff_grid(_fx())
    assert [c["level"] for c in grid[0]["cells"]] == list(HC.DIFF_KEYS)


def test_the_service_menu_row():
    from pinball_decryptor.plugins.stern import engine as E, handicap as HC, menu_settings as MS
    from pinball_decryptor.plugins.stern import service_menu as SvM
    assert len(HC.DIFF_HELP) <= 63
    assert MS.SETTINGS[MS.DIFFICULTY][1] == "GAME DIFFICULTY"
    key, values, names, opts = E._DifficultyMenu(None).wanted()
    assert (key, values, opts["default"], opts["from_zero"]) == ("difficulty", 5, 3, True)
    assert SvM.ENGINE_ORDER.index("difficulty") == SvM.ENGINE_ORDER.index("handicap") - 1


def test_the_tick_and_the_owners_values_live_in_the_project(tmp_path):
    from pinball_decryptor.plugins.stern import handicap as HC
    p = str(tmp_path)
    assert not HC.load_difficulty(p)
    HC.save_diff_custom(p, "hard", HC.BALL_SAVE, 3)
    HC.save_difficulty(p, True)                                             # the tick keeps the owner's values
    assert HC.load_difficulty(p) and HC.load_diff_custom(p) == {"hard": {HC.BALL_SAVE: 3}}
    assert not HC.load(p)                                                   # the handicaps stay their own tick
    HC.save_diff_custom(p, None, None, None)
    assert HC.load_diff_custom(p) == {} and HC.load_difficulty(p)
    with pytest.raises(HC.HandicapError):
        HC.save_diff_custom(p, "brutal", HC.BALL_SAVE, 3)


@pytest.mark.skipif(not os.path.isfile(GZ["le"]), reason="no Godzilla LE 1.16 program here")
def test_godzilla_cfg_carries_the_presets_after_the_levels(tmp_path, monkeypatch):
    from pinball_decryptor.plugins.stern import handicap as HC, mode_write as MW, sound_modes as SMo
    elf = open(GZ["le"], "rb").read()
    alone = HC.cfg_text(elf, "godzilla_le", port=_gz_port("le"), pick=False, difficulty=0x1234)
    lines = alone.splitlines()
    assert "pick off" in lines and "difficulty 0x00001234" in lines
    assert [ln.split()[1] for ln in lines if ln.startswith("preset ")] == ["0", "1", "3", "4"]   # Medium: no line
    assert not any(ln.startswith(("left ", "level ")) for ln in lines)
    both = HC.cfg_text(elf, "godzilla_le", port=_gz_port("le"), difficulty=0x1234).splitlines()
    assert both.index("difficulty 0x00001234") > max(i for i, ln in enumerate(both) if ln.startswith("level "))
    xh = next(ln for ln in lines if ln.startswith("preset 4 "))
    assert "adj:94-4:0:15" in xh                                            # Extra Hard: ball save 4 s shorter
    # Write: the difficulty alone with no GAME DIFFICULTY row is refused, not a card of nothing
    (tmp_path / ".staged_changes.json").write_text(json.dumps({"difficulty": {"on": True}}), encoding="utf-8")

    monkeypatch.setattr(HC, "title_refusal", lambda prof: "")
    monkeypatch.setattr(SMo, "title_key", lambda prof: "godzilla_le")

    class _Res:
        project = str(tmp_path)
        profile = None
        port = ""
        lines = []
    with pytest.raises(MW.ModeWriteError, match="GAME DIFFICULTY"):
        MW.handicap_into(_Res(), elf, str(tmp_path / "s"), difficulty=0)
