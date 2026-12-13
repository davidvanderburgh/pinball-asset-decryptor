"""PAD-2092 (DoomWalrus666): "record high scores for co-op, teams, and other alternative modes in the machine and ...
see them in attract mode". Co-op and the team games had boards of their own (PAD-1017, PAD-1042, PAD-1224); a
one-player game with the characters' abilities (ENHANCED STANDARD, STANDARD taken ENHANCED, a team of one) went on the
game's own boards. It gets an ENHANCED STANDARD board now, shown in attract with the others (pad_mode_runtime.c
"PAD-2092")."""
from tests import test_pad1017_coop_turns as T
from tests import test_spike2_mode_roster as R

RUNTIME = T.RUNTIME


def _src():
    return RUNTIME.read_text(encoding="utf-8")


def test_which_games_go_on_the_enhanced_standard_board(tmp_path):
    src = _src()
    fns = "\n".join(R._lift(src, s) for s in (
        "static int coop_enh_board_in(int ours, int teams, int standard, unsigned n, int plain, int classic, "
        "int insider_free,",
        "static void coop_board_name(char *out, unsigned n)"))
    main = "#include <stdio.h>\n#define pm_snprintf snprintf\n#define COOP_BOARD_ENHANCED 7u\n" + fns + r"""
#define B(...) printf("%d", coop_enh_board_in(__VA_ARGS__))
int main(void)
{
    char w[40];
    unsigned n;
    /*  ours teams std n plain classic free chal picked marked */
    B(1, 0, 1, 3, 0, 0, 0, 0, 1, 0);      /* ENHANCED STANDARD, three competing players, abilities: its board */
    B(1, 0, 0, 1, 0, 0, 0, 0, 1, 0);      /* a team of one with a character: its board */
    B(1, 0, 1, 1, 0, 1, 0, 0, 1, 0);      /* CHARACTERS (Classic): no ability, the game's own */
    B(1, 0, 1, 1, 0, 0, 1, 0, 1, 0);      /* the chooser still open (Insider's own): the game's own */
    B(1, 0, 0, 1, 1, 0, 0, 0, 0, 0);      /* NORMAL / no pick: the game's own */
    B(1, 0, 1, 1, 0, 0, 0, 0, 0, 0);      /* no character picked: the game's own */
    B(1, 0, 1, 1, 0, 0, 0, 1, 1, 0);      /* a challenge played ENHANCED: the boards it had */
    B(1, 0, 0, 3, 0, 0, 0, 0, 1, 0);      /* a co-op team of three: its n-PLAYER CO-OP board */
    B(1, 1, 0, 4, 0, 0, 0, 0, 1, 0);      /* a team game: its TEAM board */
    B(1, 0, 0, 1, 0, 0, 0, 0, 1, 1);      /* a team of one a teammate joined: the co-op board marked already */
    B(0, 0, 1, 1, 0, 0, 0, 0, 1, 0);      /* not a game of ours */
    printf("\n");
    for (n = 0; n <= 7; n++) {
        coop_board_name(w, n);
        printf("%s|", w);
    }
    printf("\n");
    return 0;
}
"""
    out = R._host_run(tmp_path, main).splitlines()
    assert out[0] == "11000000000"
    assert out[1] == ("TEAM PLAY|TEAM 2V1|2-PLAYER CO-OP|3-PLAYER CO-OP|4-PLAYER CO-OP|TEAM 3V1|6-PLAYER CO-OP|"
                      "ENHANCED STANDARD|")


def test_the_board_is_marked_at_the_games_end_and_shown_in_attract():
    src = _src()
    wrap = R._lift(src, "static unsigned chg_scores_wrap(pm_reg r0, pm_reg r1, pm_reg r2, pm_reg r3)")
    assert wrap.index("coop_scores_end();") < wrap.index("on = chg_hs.on;")      # before the wrap reads the mark
    end = R._lift(src, "static void coop_scores_end(void)\n{")
    assert "coop_scores_mark(COOP_BOARD_ENHANCED);" in end
    assert "coop_insider_free()" in end and "coop_classic()" in end
    mark = R._lift(src, "static void coop_scores_mark(unsigned n)")
    assert "chg_hs.team = n != COOP_BOARD_ENHANCED;" in mark                     # competing players: the best one
    pages = R._lift(src, "static int coop_page_names(char names[][40], int n, int cap)\n{")
    assert "t == 7u ? COOP_BOARD_ENHANCED : t % 6" in pages
    assert "coop_chal_game = own == STY_CHALLENGE ? coop.game : 0u;" in src
