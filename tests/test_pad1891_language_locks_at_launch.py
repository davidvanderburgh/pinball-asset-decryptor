"""PAD-1891 (DoomWalrus666, Godzilla Pro, Standard style): "In the original game, the language selection is locked once
you launch the ball ... ensure that the language cannot be selected anymore once the ball has been launched."

PAD-1449 round 11 made Godzilla's play-begun check (`site language_begun`) answer "not yet" for the whole intro screen
in ball 1, so a stray playfield switch after a restart could not take the PLAYER LANGUAGE SELECT bar away. That also
kept the bar and its flipper flips after the player's own launch. Now a launch ends it, as in the stock game: once ball
1 has waited in the plunger and then left it (the game's own plunger flags), the game's answer is used again."""

from tests import test_spike2_mode_roster as R
from tests.test_pad1449_start_menu_styles import _src


def test_the_language_select_is_kept_only_until_ball_1_is_launched(tmp_path):
    src = _src()
    code = r"""#include <stdio.h>
""" + R._lift(src, "static int lang_bar_kept(int in_game, int film_up, unsigned ball, int launched)\n{") + \
        R._lift(src, "static int lang_launched(unsigned game, int waits)\n{") + r"""
int main(void)
{
    /* the intro, ball 1: kept before the launch, the game's own answer after it */
    printf("%d %d|", lang_bar_kept(1, 1, 1, 0), lang_bar_kept(1, 1, 1, 1));
    /* game 1: no plunger word yet, a stray switch's moment (none waits before a serve) - not a launch; then the ball
     * waits and leaves: launched, and it stays so for the game; a new game forgets it until its own ball has left.
     * One call per statement: printf's arguments have no fixed order */
    static const unsigned game[] = { 1, 1, 1, 1, 1, 1, 2, 2, 2 };
    static const int waits[] = { -1, 0, 1, 0, 1, -1, 0, 1, 0 };
    unsigned k;
    for (k = 0; k < sizeof game / sizeof game[0]; k++) printf("%d", lang_launched(game[k], waits[k]));
    printf("\n");
    return 0;
}
"""
    assert R._host_run(tmp_path, code, flags=("-no-pie",)).strip() == "1 0|000111001"


def test_the_play_begun_hook_feeds_the_launch_from_the_plunger_flags():
    on = R._lift(_src(), "static int on_language_begun(pm_reg *r, unsigned n)\n{")
    assert "lang_launched(game, coop_ball_waits())" in on
    assert on.index("lang_launched(") < on.index("lang_bar_kept(")
