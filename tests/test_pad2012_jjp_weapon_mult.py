"""PAD-2012: Godfather's weapon multiplier reaches a custom mode's code (API 11).

The game pays every award through weapon_calc_score (points times the running weapon's table entry), but a mode
pays through score_add_to_player_up directly, so jm_score stays 1x.  jm_score_weapon pays through the game's own
weapon_calc_score and jm_weapon_mult reads it; titles without the weapon answer 1x.  The rig run (Godfather
02.03 with Kiss the Ring) is the proof; these tests hold the parts together."""
import os
import re

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RIG = os.path.join(HERE, "tools", "jjp_emu")


def _read(*parts):
    return open(os.path.join(RIG, *parts), encoding="utf-8").read()


def _body(src, head):
    i = src.index(head)
    return src[i:src.index("\n}", i)]


def test_the_runtime_resolves_the_games_weapon_calc_by_its_mangled_name():
    src = _read("jjpmodes.c")
    assert 'sym("_Z17weapon_calc_scorey")' in src          # weapon_calc_score(unsigned long long)
    assert re.search(r"static unsigned long long \(\*weapon_calc\)\(unsigned long long\);", src)


def test_jm_weapon_mult_answers_1x_without_the_weapon_or_a_game():
    body = _body(_read("jjpmodes.c"), "JMAPI float jm_weapon_mult(void)")
    assert "if (!weapon_calc || !in_game()) return 1.0f;" in body
    assert "weapon_calc(1000ULL)" in body                # read through the game's own sum, grace included


def test_jm_score_weapon_pays_through_the_weapon_and_counts_what_it_paid():
    body = _body(_read("jjpmodes.c"), "JMAPI long long jm_score_weapon(long long pts)")
    assert "weapon_calc((unsigned long long)pts) : pts" in body
    assert "mode_score(m, pay);" in body and "m->total += pay;" in body
    assert "return pay;" in body
    assert "if (!m || !running(m) || pts <= 0) return 0;" in body


def test_plain_jm_score_is_unchanged_so_existing_modes_pay_as_before():
    body = _body(_read("jjpmodes.c"), "JMAPI void jm_score(long long pts)")
    assert "weapon" not in body


def test_the_header_is_api_11_with_both_calls():
    h = _read("modes", "sdk", "jjp_mode.h")
    api = int(re.search(r"#define JM_API (\d+)", h).group(1))
    assert api >= 11 and "11 (PAD-2012): jm_weapon_mult, jm_score_weapon" in h     # a later API keeps both calls
    assert "float jm_weapon_mult(void);" in h
    assert "long long jm_score_weapon(long long pts);" in h


def test_the_mode_docs_carry_both_calls():
    doc = _read("MODES.md")
    assert "`jm_score_weapon(points)`" in doc and "`jm_weapon_mult()`" in doc
    assert "Godfather's weapon" in doc
