"""PAD-1992: a challenge game ends with its challenge, and keeps its own score table.

David: "since this is a "challenge mode" start, it shouldn't go back in to the
full game afterwards and we should have our own challenge high score table that
gets saved and shown in attract".

* ``game_over = yes`` on a ``game_type`` mode: when the challenge ends the
  flippers go off and the game's modes stay held off while the balls drain; the
  ball-end prologue hook drops extra balls and, for the last player, takes the
  ball as the game's last, so the game ends.
* ``score_table = N``: the challenge totals only, kept in /jjpe/perm/padmodes,
  initials entered on the game's own entry screen (the table is one more of the
  game's HighScoreToDate tables), shown in attract in the mode's look, cleared
  with the game's own high score reset.  A challenge game goes on none of the
  game's own tables (David: Today's High Score is for full games only).
"""
import os
import re

from tests.test_jjp_mode_sdk import PLAYED_PORT, _folder, _load

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JJP = os.path.join(ROOT, "tools", "jjp_emu")


def _src(name="jjpmodes.c"):
    with open(os.path.join(JJP, name), encoding="utf-8") as f:
        return f.read()


def _body(c, head):
    i = c.index(head)
    j = c.index("\n}\n", i)
    return c[i:j]


def test_the_keys_are_read():
    c = _body(_src(), "static void apply_kv(")
    for k in ("game_over", "score_table", "score_table_title", "score_table_at", "score_table_picture",
              "score_table_picture_at", "score_table_panel_color", "score_table_title_color",
              "score_table_line_color", "score_table_font_title", "score_table_font_line",
              "score_table_every", "score_table_seconds"):
        assert '"%s"' % k in c, k


def test_the_game_ends_at_the_ball_end_of_the_last_player():
    c = _src()
    b = _body(c, "static int hk_ch_ball_end(void *a)\n{")
    assert "ch_ends()" in b and "ch_mode->game_over" in _body(c, "static int ch_ends(void)")   # PAD-2132: or a practice game
    assert "gf_xball" in b and "gf_bpg" in b and "gf_players" in b
    assert "the game ends here" in b and "comes next" in b
    # its hook goes on the ball-end prologue, before the game decides what comes next
    assert re.search(r'HookBallEndFinish_.*hk_ch_ball_end', c, re.S)
    # the ball number is only written where the getter was decoded as expected
    assert "static int *ch_ball_var(" in c
    # flippers off at the challenge's end, back at the next ball's start
    over = _body(c, "static void ch_over(")
    assert "fl_set(FL_CHALLENGE, 1" in over and "drain_begin(m->name)" in over
    assert "fl_set(FL_CHALLENGE | FL_PRACTICE, 0" in _body(c, "static void played_ball_start(")
    # a challenge earned inside a normal game is left alone: only the picked game type ends the game
    assert "ch_ends()" in b and "ch_mode &&" in _body(c, "static int ch_ends(void)")   # PAD-2132: the check is ch_ends()


def test_the_table_is_kept_atomically_and_reset_with_the_games():
    c = _src()
    save = _body(c, "static void ts_save(")
    assert ".new" in save and "fsync" in save and "rename" in save
    assert "/padmodes/" in _body(c, "static void ts_path(") or "/padmodes/" in c
    assert "JJP_MODS_PERM" in c
    assert re.search(r'HookHighScoreReset_.*hk_ts_reset', c, re.S)


def test_initials_go_through_the_games_own_entry():
    """David: "the existing score entry UI should be followed, not reinvented"."""
    c = _src()
    inst = _body(c, "static void hs_install(void)")
    # our table is one more node on the game's own high score list, so its game end enters it
    assert "_ZN15HighScoreToDate9hstd_listE" in inst and "hs_vt + 2" in inst
    assert "hs_install();" in _body(c, "static void ch_install(")
    # the entered initials go to the mode's own file, never the game's
    store = _body(c, "static void hs_store(")
    assert "ts_save(m," in store and "ch_game_ended = 1" in store
    assert "m->ts_post" in _body(c, "static void hs_check(")
    # no entry screen of our own any more
    for gone in ("TE_SET", "draw_entry", "ts_swallow", "te_next"):
        assert gone not in c, gone
    assert "draw_table(ts_show);" in c
    assert "ts_frame();" in _body(c, "al_flip_display(")


def test_a_challenge_game_goes_on_none_of_the_games_tables():
    """David: "the todays high score should only be for full games, not challenge modes"."""
    c = _src()
    en = _body(c, "static unsigned char hs_game_enabled(void *o)")
    assert "ch_in_game ? 0 : hsw[i].orig(o)" in en
    assert "hs_game_enabled" in _body(c, "static void hs_install(void)")
    # on from a challenge game's start till attract; ours in the games that count for it (PAD-2536)
    assert "ch_in_game = ch_mode != NULL;" in c
    assert "ch_in_game = 0;" in c[c.index("static int hk_attract(void *a) {"):][:300]
    assert "return ts_counts(h->m) != 0;" in _body(c, "static unsigned char hs_enabled(")
    assert "return 0; }   /* no credits for a mode's table */" in c


def test_the_checker_takes_the_keys(tmp_path):
    mm = _load("mkjjpmodes")
    (tmp_path / "ring.png").write_bytes(b"\x89PNG")
    d = _folder(tmp_path, {
        "1_ring.mode": "game_type = RING\nshots = switch_target_jam\ngame_over = yes\nscore_table = 5\n"
                       "score_table_title = HIGH SCORES\nscore_table_picture = ring.png\n"
                       "score_table_at = 30 46 40 50\nscore_table_panel_color = 000000c8\n"
                       "score_table_every = 45\nscore_table_seconds = 8\n",
    })
    modes, problems = mm.check_modes(d, PLAYED_PORT)
    assert problems == [], problems


def test_the_checker_names_a_challenge_without_a_game_type(tmp_path):
    mm = _load("mkjjpmodes")
    d = _folder(tmp_path, {
        "1.mode": "start = switch_target_jam\nshots = switch_target_jam\ngame_over = yes\nscore_table = 3\n",
        "2.mode": "game_type = TWO\nshots = switch_target_jam\nscore_table = 12\n",
    })
    text = "\n".join(mm.check_modes(d, PLAYED_PORT)[1])
    assert "1.mode: game_over without a game_type" in text
    assert "1.mode: score_table" not in text   # PAD-2536: a table needs no game type
    assert "2.mode: score_table 12: the table keeps 1 to 10 places" in text


def test_the_app_shows_the_keys():
    from pinball_decryptor.plugins.jjp import custom_modes as cm
    groups = dict(cm.FORM_GROUPS)
    group = groups["Challenge game"] + groups["High score table"]
    mm = _load("mkjjpmodes")
    for k in group:
        assert k in cm.LABELS, k
        assert k in mm.KEYS, k   # the checker knows every key the form writes
    for k in ("game_over", "score_table", "score_table_every", "score_table_seconds"):
        assert k in cm.DEFAULTS, k
    assert cm.DEFAULTS["score_table"] == "0" and cm.DEFAULTS["game_over"] == "no"
