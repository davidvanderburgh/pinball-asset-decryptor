"""PAD-2222: Godzilla's split flipper battle with two players logged in (DoomWalrus666: "it goes back to the fighter
select screen after the victory instead of ending the game"). The battle ended player 1's ball only, so the PAD-696
turn rule played the pick again for player 2. A mode can now end the game for every player: the runtime lowers the
game's count of players to the current one (as co-op does), and on a port without that count each later player's
ball ends as it starts. The rule is lifted from the runtime and run on the desk; the wiring is read."""
import os
import shutil
import subprocess

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SDK = os.path.join(ROOT, "tools", "spike2_emu", "modes", "sdk")
CC = shutil.which("gcc") or shutil.which("cc")
needs_cc = pytest.mark.skipif(not CC or os.name == "nt", reason="needs a C compiler (WSL or Linux)")


def _read(name):
    with open(os.path.join(SDK, name), encoding="utf-8") as f:
        return f.read()


def _lift(src, signature):
    i = src.index(signature)
    while src.find(";", i) < src.find("{", i):
        i = src.index(signature, i + 1)
    depth = 0
    for k in range(src.index("{", i), len(src)):
        depth += {"{": 1, "}": -1}.get(src[k], 0)
        if depth == 0:
            return src[i:k + 1]
    raise AssertionError("unbalanced braces after " + signature)


@needs_cc
def test_a_later_players_turn_is_over_when_the_mode_ended_that_game(tmp_path):
    code = "#include <stdio.h>\n" + _lift(_read("pad_mode_runtime.c"), "static int chg_turn_over(") + r"""
int main(void)
{
    /* over_set, over_game, game (now), player */
    printf("%d", chg_turn_over(1, 7, 7, 2));    /* ended this game: player 2's turn is over */
    printf("%d", chg_turn_over(1, 7, 7, 4));    /* and player 4's */
    printf("%d", chg_turn_over(1, 7, 8, 2));    /* the next game: plays again */
    printf("%d", chg_turn_over(0, 7, 7, 2));    /* the mode never ended it */
    printf("%d", chg_turn_over(1, 7, 7, 0));    /* attract */
    printf("%d\n", chg_turn_over(1, 7, 7, 5));  /* never past player 4 */
    return 0;
}
"""
    (tmp_path / "t.c").write_text(code)
    r = subprocess.run([CC, "-std=gnu17", "-Wall", "-o", str(tmp_path / "t"), str(tmp_path / "t.c")],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert subprocess.run([str(tmp_path / "t")], capture_output=True, text=True).stdout.strip() == "110000"


def test_the_runtime_ends_the_game_for_every_player():
    src = _read("pad_mode_runtime.c")
    end = _lift(src, "int pm_challenge_end_game(void)")
    assert "if (!pm_challenge_end_ball()) return 0;" in end          # this ball ends as before
    assert "chg_over_set = 1;" in end and "chg_over_game = chg_game_now();" in end
    assert "= (unsigned char)p;" in end                               # the game's count of players -> this one
    assert 'data("coop_players")' in _lift(src, "unsigned pm_players(void)")
    turn = _lift(src, "static int chg_next_turn(void)")
    assert "chg_turn_over(chg_over_set, chg_over_game, chg_game_now(), p)" in turn and "return -2;" in turn
    assert "chg_end_owed = 1;" in turn[turn.index("chg_turn_over("):]  # a port without the count: the ball ends
    start = _lift(src, "static void challenge_ball_start(void)")
    assert start.index("if (again == -2) return;") < start.index("if (k >= 0")   # no pick played again
    assert "chg_over_set = 0;" in _lift(src, "static void chg_picked(")   # a new pick is a new game's
    hdr = _read("pad_mode.h")
    assert "int pm_challenge_end_game(void);" in hdr and "unsigned pm_players(void);" in hdr
    doc = _read("MODE_PARAMETERS.md")
    assert "`pm_challenge_end_game()`" in doc and "`pm_players()`" in doc


def test_the_battle_ends_the_game_and_holds_its_cover():
    src = _read("battle_mode.c")
    assert "pm_challenge_end_game()" in _lift(src, "static int end_game(")
    pick = _lift(src, "static int on_pick(")
    assert pick.index("if (running) {") < pick.index("b.phase = P_WAIT;")   # a pick while it runs never restarts it
    assert "b.phase = P_IDLE;" in _lift(src, "static void begin_fight(")
    tick = _lift(src, "static void on_tick(void)")
    # the cover stays up through the ball's end until the game is over, not when pm_in_game dips between players
    assert "if (!pm_in_game() && !b.wait_ball && !pm_ball_end_holding() && !more_balls()) { finish(\"the game ended\"); return; }" in tick
    assert "if (pm_in_game()) gap_t0 = 0;" in tick
    assert "if (!b.ended || pm_players() || !pm_player()) return 0;" in _lift(src, "static int more_balls(void)")


def test_the_next_battles_pictures_are_read_ahead_again():
    # the read-ahead is used up by the first battle; without it the third game's start menu read 96 MB in the tick
    src = _read("battle_mode.c")
    assert "reread_at = now_set();" in _lift(src, "static void finish(")
    tick = _lift(src, "static void on_tick(void)")
    at = tick.index("if (reread_at && now_ms() - reread_at > 3000u)")
    assert "pm_gfx_preload(cfg.gfx)" in tick[at:at + 400]


def test_the_ending_says_which_building_it_draws():
    src = _read("battle_mode.c")
    draw = _lift(src, "static void draw_ending(")
    assert "if (!b.bld_said) {" in draw and "the building picture (%ux%u)" in draw
    assert "b.bld_said = 0;" in _lift(src, "static void ending(")


def test_titles_draw_over_the_fighters():
    """DoomWalrus666: "Destoroyah's character sprites wing was in front of the ROUND 2 title". Depths draw lowest
    first; the round card's title sat at 2, under player 2's fighter (2.1). The round card's and the ending's titles
    now draw over the fighters and everything they throw."""
    import re
    src = _read("battle_mode.c")
    d_title = float(re.search(r"#define D_TITLE ([0-9.]+)f", src).group(1))
    fighter = _lift(src, "static void draw_fighter(")
    depths = [float(x) for x in re.findall(r"\b(?:spark|frame|box|otext|text|body)\([^;]*?, ([0-9.]+)f?\);", fighter)]
    assert depths and d_title > max(depths)
    assert d_title > 2 + 0.1 + 1e-6                      # the fighters' bodies: 2, and 2.1 for player 2
    ready = _lift(src, "static void draw_ready(")
    assert re.search(r'"ROUND %d", b\.round \+ 1\);\s*text\(line,[^;]*D_TITLE\);', ready)
    ending = _lift(src, "static void draw_ending(")
    for words in ('"%s WINS!"', '"A DRAW!"', '"ROUNDS WON  %d  -  %d"'):
        at = ending.index(words)
        assert "D_TITLE" in ending[at:ending.index(";", ending.index("text(", at))], words
    assert not re.search(r"text\([^;]*, [0-3](\.[0-9]+)?f?\);", ending.split("draw_count")[0].split("draw_fighter(1);")[-1])


def test_the_victory_screen_says_what_its_numbers_are():
    """PAD-2702 (DoomWalrus666 read a bare "17 - 10" as games won so far): the last line names them."""
    draw = _lift(_read("battle_mode.c"), "static void draw_ending(")
    assert '"HEALTH LEFT  %s  -  %s", num1(h0, b.health[0]), num1(h1, b.health[1])' in draw
    assert '"ROUNDS WON  %d  -  %d", b.wins[0], b.wins[1]' in draw


@needs_cc
def test_the_combos_always_come_right_before_the_last_round(tmp_path):
    """PAD-2078 (DoomWalrus666: "if Combo Round is active/ON, please make sure it is always played prior to the LAST
    ROUND"): the runtime's own round end, played through for 1 to 9 rounds, the normal battle and the tournament, with
    the combo phase on and off, and with a knockout in every tournament round."""
    src = _read("battle_mode.c")
    code = r"""
#include <stdio.h>
#define NROUND 9
#define P_READY 1
#define P_RWIN 2
#define A_IDLE 0
#define D1 "%d"
#define T1(x) (x)
#define PM_RGB(r, g, b) 0
#define pm_snprintf snprintf
#define pm_log(...) ((void)0)
struct { int phase, note_until, save_owed, rw_over, rw_tie, rw_t0, act[2], guard, kept_at, draining, home, tourney, round, combo, trough, health[2], full, hits[2], hits0[2], round_won,
         res[NROUND], tot_health[2], wins[2]; unsigned nrounds; unsigned long drain_t0; } b;
static struct { unsigned rgb; } F;   static struct { unsigned rwin; } cfg;
static int pm_trough_end_known(void) { return 1; }
static int done;
#define fig(s) (&F)
static void clear_timed(void) {}      static void guard_off(void) {}   static void lamps_off(void) {}
static int pm_trough_kept(void) { return 0; }                          static void pm_ball_save(int s) { (void)s; }
static int pm_balls_in_play(void) { return 1; }                        static unsigned long now_ms(void) { return 0; }
static int pm_trough_hold(int on) { return on; }                       static int pm_drain_all(void) { return 1; }
static void pm_gfx_cover(int on, int c) { (void)on; (void)c; }         static int pm_drain_to_one(void) { return 0; }
static void pm_ball_save_end(void) {}  static void pm_flippers(int on) { (void)on; }
static void hold(int on) { (void)on; }                                 static void phase(int p) { b.phase = p; }
static void note(const char *t, unsigned c, int ms) { (void)t; (void)c; (void)ms; }
static void tourney_round(void) { b.health[0] = b.health[1] = b.full; }
static void combo_start(void) { printf("C"); b.trough = 0; if (b.tourney) tourney_round(); }
static int tied(void) { return 0; }                                    static void tie_start(void) {}
static void ending(const char *why) { (void)why; done = 1; }
""" + _lift(src, "static int tourney_round_over(void)") + "\n" + _lift(src, "static void round_next(void)") + "\n" + _lift(src, "static void round_end(void)") + r"""
int main(void)
{
    int tour, combo, ko, n;
    for (tour = 0; tour < 2; tour++) for (combo = 0; combo < 2; combo++) for (ko = 0; ko <= tour; ko++)
        for (n = 1; n <= NROUND; n++) {
            memset(&b, 0, sizeof b);
            cfg.rwin = ko ? 3 : 0;         /* PAD-2844: with the round winner's screen, and without */
            b.tourney = tour; b.nrounds = (unsigned)n; b.combo = combo && n >= 2;
            b.full = b.health[0] = b.health[1] = 100;
            printf("%d %d %d %d ", tour, combo, ko, n);
            for (done = 0; !done;) {
                printf("%d", b.round + 1);
                if (ko) b.health[1] = 0;
                b.phase = 0;
                round_end();
                if (b.phase == P_RWIN) round_next();
            }
            printf("\n");
        }
    return 0;
}
"""
    (tmp_path / "t.c").write_text(code.replace("#include <stdio.h>", "#include <stdio.h>\n#include <string.h>"))
    r = subprocess.run([CC, "-std=gnu17", "-Wall", "-o", str(tmp_path / "t"), str(tmp_path / "t.c")],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    out = subprocess.run([str(tmp_path / "t")], capture_output=True, text=True, timeout=20).stdout.splitlines()
    assert len(out) == 54
    for line in out:
        _tour, combo, _ko, n, played = line.split()
        rounds = "".join(str(k) for k in range(1, int(n) + 1))
        want = rounds[:-1] + "C" + rounds[-1:] if combo == "1" and n != "1" else rounds
        assert played == want, line
    # and nothing else moves the fight on to another round or starts the combos
    assert src.count("b.round++") == 1 and src.count("combo_start();") == 1
