"""Nathan Hestley (2026-12-01): the Co-op & Teams grid and ALTERNATIVE MODES' three rows.

Nathan: a "Co-Op/Teams grid of checkboxes" - Standard, Co-op, Teams (and, his answer 2, Challenges), each Normal /
Characters / Enhanced - is the card author's; the service menu's ALTERNATIVE MODES is the operator's: 1 Off, 2 Normal
Only, 3 All Alternative Modes (stored 0 / 1 / 2), and at All three more rows: Modes Available (Standard only / Co-op
only / Teams only / All), Default Style (Normal / Characters / Enhanced) and Style Selection (Default only / Player
choice). "service menu can only choose from what the grid allows". His answer 6: the Modes tab's "Style picked" goes -
Style Selection is the operator's. Only "IF service menu item = this then.." checks in front of his chooser code.
"""
import inspect
import json
import os

import pytest

from pinball_decryptor.plugins.stern import coop_play as CP
from pinball_decryptor.plugins.stern import engine as E
from pinball_decryptor.plugins.stern import menu_settings as MS
from pinball_decryptor.plugins.stern import service_menu as SM

_SRC = os.path.join(os.path.dirname(__file__), "..", "tools", "spike2_emu", "modes", "sdk", "pad_mode_runtime.c")
_GZ_HEAD = b"\x7fELF\x01\x01" + bytes(58)


def _src():
    return open(_SRC, encoding="utf-8").read()


def _project(tmp_path, data):
    p = str(tmp_path / "proj")
    os.makedirs(p, exist_ok=True)
    with open(os.path.join(p, ".staged_changes.json"), "w", encoding="utf-8") as f:
        json.dump(data, f)
    return p


def _log(*a, **k):
    pass


# ---- the grid ------------------------------------------------------------------------------------------------------
def test_the_grid_starts_as_every_card_played_before(tmp_path):
    """No grid kept: everything but a challenge's Characters and Enhanced (PAD-1449 round 5), and no coop.cfg line."""
    p = _project(tmp_path, {"coop_play": {"on": True}})
    assert CP.GRID_GROUPS == ("standard", "coop", "teams", "challenge")
    assert CP.load_grid(p) == CP.GRID_STOCK == 0x3FF
    ticks = CP.grid_ticks(CP.GRID_STOCK)
    assert [k for k, v in ticks.items() if not v] == ["challenge:characters", "challenge:enhanced"]
    assert CP.grid_line(p) == ""


def test_a_cell_ticked_or_unticked_is_kept_and_written(tmp_path):
    p = _project(tmp_path, {"coop_play": {"on": True}})
    CP.save_grid(p, "teams", "enhanced", False)
    CP.save_grid(p, "challenge", "characters", True)
    mask = CP.load_grid(p)
    assert not mask & CP.grid_bit("teams", "enhanced") and mask & CP.grid_bit("challenge", "characters")
    assert mask == (0x3FF & ~(1 << 8)) | (1 << 10)
    assert CP.grid_line(p) == "grid %d\n" % mask
    CP.save_grid(p, "teams", "enhanced", True)
    CP.save_grid(p, "challenge", "characters", False)
    assert CP.load_grid(p) == CP.GRID_STOCK and "grid" not in json.load(
        open(os.path.join(p, ".staged_changes.json")))["coop_play"]          # back to stock: nothing kept
    CP.save(p, False)
    CP.save_grid(p, "coop", "normal", False)
    CP.save(p, True)                                                          # the co-op switch keeps the grid
    assert not CP.load_grid(p) & CP.grid_bit("coop", "normal")


def test_the_games_own_normal_is_always_offered(tmp_path):
    p = _project(tmp_path, {"coop_play": {"on": True}})
    for g, st in CP.GRID_ALWAYS:
        CP.save_grid(p, g, st, False)
        assert CP.load_grid(p) & CP.grid_bit(g, st)


# ---- ALTERNATIVE MODES and its rows ---------------------------------------------------------------------------------
def test_the_rows_their_captions_and_help(tmp_path):
    assert MS.SETTINGS[MS.ALT_AVAIL][1:3] == ("MODES AVAILABLE", "Modes Available")
    assert MS.SETTINGS[MS.ALT_STYLE][1:3] == ("DEFAULT STYLE", "Default Style")
    assert MS.SETTINGS[MS.ALT_PICK][1:3] == ("STYLE SELECTION", "Style Selection")
    for text in (CP.ALT_HELP, CP.AVAIL_HELP, CP.STYLE_ROW_HELP, CP.PICK_HELP):
        assert len(text) <= 63                                                # the spare help lines' room
    assert CP.ALT_HELP == "0 Off. 1 Normal only. 2 All, as the next 3 settings say"
    p = _project(tmp_path, {"coop_play": {"on": True, "row": True, "style": "characters"}})
    assert CP.alt_rows(p) == [("alt_avail", 4, CP.AVAIL_HELP, 4), ("alt_style", 3, CP.STYLE_ROW_HELP, 2),
                              ("alt_pick", 2, CP.PICK_HELP, 2)]
    CP.save_alt_default(p, "avail", "teams")
    CP.save_alt_default(p, "pick", "default")
    assert CP.alt_defaults(p) == {"avail": "teams", "pick": "default"}
    assert [r[3] for r in CP.alt_rows(p)] == [3, 2, 1]
    with pytest.raises(ValueError):
        CP.save_alt_default(p, "avail", "nonsense")


def test_style_picked_is_gone_and_old_projects_read_as_alternative_modes(tmp_path):
    """Nathan's answer 6: the service menu's row is always ALTERNATIVE MODES; v1.635.0's "service" starts STYLE
    SELECTION on Default only, "both" on Player choice; an Off / On row's project gets ALTERNATIVE MODES too."""
    for kept, pick in (("service", "default"), ("both", "player"), ("alt", "player"), (None, "player")):
        raw = {"on": True, "row": True}
        if kept:
            raw["place"] = kept
        p = _project(tmp_path / str(kept), {"coop_play": raw})
        assert CP.menu_asked(p) and CP.load_place(p) == "alt"
        assert CP.alt_defaults(p)["pick"] == pick
        assert CP.menu_row(p) == (3, (), 3, CP.ALT_HELP)
        assert CP.place_line(p, _GZ_HEAD) == "styles alt\n"
        assert E._CoopMenu(_log, p).wanted()[0] == "alt_modes"
    p = _project(tmp_path / "none", {"coop_play": {"on": True}})
    assert CP.load_place(p) == "start" and CP.place_line(p, _GZ_HEAD) == ""


def test_the_write_asks_for_the_four_rows_together(tmp_path):
    p = _project(tmp_path, {"coop_play": {"on": True, "row": True}, "handicap": {"on": True},
                            "service_menu": {"order": ["handicap", "alt_pick", "coop_play"]}})
    jobs = E._alt_row_jobs(p, _log)
    assert [j.wanted() for j in jobs] == [
        ("alt_avail", 4, (), {"default": 4, "help_text": CP.AVAIL_HELP, "from_zero": True}),
        ("alt_style", 3, (), {"default": 1, "help_text": CP.STYLE_ROW_HELP, "from_zero": True}),
        ("alt_pick", 2, (), {"default": 2, "help_text": CP.PICK_HELP, "from_zero": True})]
    keys = [r[0] for r in SM.wanted(p)]
    i = keys.index("alt_modes")
    assert keys[i:i + 4] == ["alt_modes", "alt_avail", "alt_style", "alt_pick"]   # always together, in their order
    assert "handicap" in keys
    p2 = _project(tmp_path / "off", {"coop_play": {"on": True}})
    assert not any(k.startswith("alt_") for k in (r[0] for r in SM.wanted(p2)))  # unticked: no rows


def test_the_card_names_the_rows_and_the_grid(tmp_path):
    from pinball_decryptor.plugins.stern import mode_write as MW
    assert CP.alt_lines({"alt_style": 0xFADE0008, "alt_avail": 0xFADE0004, "alt_pick": 0}) == (
        "alt_avail 0xfade0004\nalt_style 0xfade0008\n")                       # a row that did not go in: no line
    src = inspect.getsource(MW.coop_into)
    assert "text += CP.grid_line(project)" in src and "text += CP.alt_lines(rows or {})" in src
    assert "rows=coop_rows" in inspect.getsource(MW.plan)
    eng = inspect.getsource(E)
    assert "coop_rows = {m.KEY: m.setting.live for m in alt_menus if m.ok}" in eng
    assert "coop_rows=coop_rows," in eng


# ---- the runtime -----------------------------------------------------------------------------------------------------
def test_the_runtime_reads_the_lines():
    src = _src()
    for word in ('"grid "', '"alt_avail "', '"alt_style "', '"alt_pick "'):
        assert "str_starts(s, %s)" % word in src
    assert "#define COOP_GRID_STOCK 0x3FFu" in src


def test_only_checks_in_front_of_the_chooser():
    """Nathan's rule: his lines unchanged, each check a line of its own."""
    from tests import test_spike2_mode_roster as R
    src = _src()
    kind = R._lift(src, "static unsigned sty_menu_kind(void)\n{")
    assert kind.index("sty_grid_closes(tm.pending ? tm.kind : tm.own)") < kind.index("if (tm.pending)")
    walk = R._lift(src, "static void sty_menu_walk(pm_reg *buttons, unsigned lbit, unsigned rbit)\n{")
    assert walk.index("smn.at = ((smn.at + w) % 3 + 3) % 3;") < walk.index("smn.at = sty_grid_skip(smn.kind, smn.at, w);")
    tick = R._lift(src, "static void sty_tick(void)\n{")
    assert tick.index("sty.at = ((sty.at + w) % 3 + 3) % 3;") < tick.index("sty.at = sty_grid_skip(sty.kind, sty.at, w);")
    go = R._lift(src, "static void sty_menu_go(void)\n{")
    assert go.index("if (coop_regular_only()) smn.go_style = 1;") < go.index("smn.go_style = sty_grid_style(kind,")
    begin = R._lift(src, "static void sty_begin(unsigned kind)\n{")
    assert begin.index("if (sty_default_normal(") < begin.index("sty_grid_closes(kind)") < begin.index("sty_open(kind);")
    own = R._lift(src, "static void sty_menu_own(unsigned own)\n{")
    assert "if (asked == STY_CHALLENGE && !sty_grid_closes(asked)) own = asked;" in own
    assert "nk = team_menu_kinds_shown(kinds);" in R._lift(src, "static void team_menu_built(pm_reg *r)\n{")


GRID_MAIN = r"""
#include <stdio.h>
#define STY_STANDARD 7u
#define STY_CHALLENGE 8u
#define TEAM_TEAMS 9u
@FNS@
int main(void)
{
    unsigned g, st, a;
    int alt;
    /* stock grid, no row: every style but a challenge's C / E */
    for (g = 0; g < 4; g++) for (st = 1; st <= 3; st++) printf("%d", sty_grid_ok(0x3FFu, g, st, -1, 3));
    printf(" ");
    /* Off: the game's own Normal only; Normal only: Normal everywhere */
    for (alt = 0; alt <= 1; alt++) {
        for (g = 0; g < 4; g++) for (st = 1; st <= 3; st++) printf("%d", sty_grid_ok(0xFFFu, g, st, alt, 3));
        printf(" ");
    }
    /* All, each MODES AVAILABLE */
    for (a = 0; a <= 3; a++) {
        for (g = 0; g < 4; g++) for (st = 1; st <= 3; st++) printf("%d", sty_grid_ok(0xFFFu, g, st, 2, a));
        printf(" ");
    }
    /* the default falls back to the first the grid allows: co-op Enhanced only ticked, Characters wanted */
    printf("%u%u%u", sty_grid_fallback(1u << 5, 1, 2, -1, 3), sty_grid_fallback(0, 1, 2, -1, 3),
           sty_grid_fallback(0, 0, 3, -1, 3));
    printf(" %u%u%u%u%u%u\n", sty_group(STY_STANDARD), sty_group(1), sty_group(4), sty_group(TEAM_TEAMS),
           sty_group(STY_CHALLENGE), sty_group(2));
    return 0;
}
"""


def test_the_grid_rule_compiled(tmp_path):
    """Compiled from the runtime itself: who may be played at which style, for every row value."""
    from tests import test_spike2_mode_roster as R
    R._cc()                                             # skips with no ELF toolchain (Windows, macOS)
    src = _src()
    fns = "\n".join(R._lift(src, s) for s in ("static unsigned sty_group(unsigned kind)\n{",
                                              "static int sty_grid_ok(unsigned grid, unsigned group, unsigned st, int alt, unsigned avail)\n{",
                                              "static unsigned sty_grid_fallback(unsigned grid, unsigned group, unsigned want, int alt, unsigned avail)\n{"))
    out = R._host_run(tmp_path, GRID_MAIN.replace("@FNS@", fns)).strip()
    assert out == ("111111111100 "                       # stock: challenge Normal only
                   "100000000100 100100100100 "          # Off / Normal only
                   "111000000111 100111000100 100000111100 111111111111 "   # Standard / Co-op / Teams only / All
                   "301 012230")                         # fallbacks (0: none; the game's own Normal); groups


def test_the_write_says_what_the_grid_offers():
    mask = CP.GRID_STOCK & ~(0b111 << 6) & ~CP.grid_bit("coop", "characters") | CP.grid_bit("challenge", "characters")
    assert CP.grid_words(mask) == ("Standard Normal, Characters, Enhanced; Co-op Normal, Enhanced; Teams none (not on "
                                   "the start menu); Challenges Normal, Characters")
    from pinball_decryptor.plugins.stern import mode_write as MW
    assert "CP.grid_words(CP.load_grid(project))" in inspect.getsource(MW.coop_into)
