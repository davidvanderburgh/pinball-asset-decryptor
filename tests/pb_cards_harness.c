/* PAD-2496: tools/padvm/pbcards.h and tools/jjp_emu/padcards.h on their own (tests/test_pad2496_pb.py builds and runs it):
 * the characters, the awards and the game's own ball save, with pb_select_harness.c's stand-in game. Prints "ok" last. */
#define PB_CARDS
#include "pb_select_harness.c"
#undef main
static int pl_hc_save[7], level[5];
static int pl_hc(int up) { return level[up]; }
static int waiting;                          /* PAD-2690: the names, and a level with one, may still come */
static int names_waiting(void) { return waiting; }
#include "pbcards.h"

static uint8_t up = 1, timer;
static void save_add(unsigned s) { timer = (uint8_t)(timer + s); }
static void tick(int live, int pf, int new_ball) { cd_tick(live, up, pf, new_ball); sel_tick(live, 0, live, up); }

int main(void)
{
    PM.player_up = &up; PM.save_add = save_add; save_at = &timer;
    PM.n = 0;
    pm_mode_t *m = mode(0, "CARROT", "Carrot");
    m->b_seconds = 30; m->b_complete = 3; m->b_start_count = 1; m->b_ball_save = 0;
    cd_cfg("awards", "on"); cd_cfg("characters", "on");
    CK(cd_ready(1) && cr_n == 4 && aw_n == 4);
    CO.game = 1; CO.players = 1; pl_hc_save[3 - 2] = -4;

    tick(1, 0, 1); CK(PB.menu_i < 0);                             /* one player so far: none picks */
    CO.players = 2; timer = 9;
    L[0] = 0; tick(1, 0, 0);
    SAID("characters: player 1 picks from THE CLOCK, THE ACE, THE STAR, THE GUARD");
    CK(PB.menu_i == PB_LIST && !strcmp(PB_L.title, "PLAYER 1: MODES LAST LONGER") && PB.menu_secs == 20);
    PB.menu_sel = 2; sel_moved(); CK(!strcmp(PB_L.title, "PLAYER 1: MODES SCORE DOUBLE"));
    L[0] = 0; pb_menu_close(1); SAID("characters: player 1 is THE STAR (double_points)");
    CK(!PG.on && cd_pts(100) == 200 && cd_pts(0) == 0);
    tick(1, 0, 0); CK(PB.menu_i < 0 && timer == 9);               /* picked; level 0 leaves the save alone */
    T = 110; tick(1, 1, 0); T = 130.5; cd_count(AW_STARTED, 1, 1); cd_count(AW_MODE_POINTS, 1, 700);
    tick(0, 0, 0); CK(aw_count[AW_BALL][1] == 20);

    /* player 2, two levels easier to beat: launching takes the one shown, the game's 9 s save is 5 */
    up = 2; level[2] = -2; timer = 9; L[0] = 0;
    tick(1, 0, 1); SAID("player 2 picks from THE CLOCK, THE ACE, THE GUARD"); CK(timer == 9);
    waiting = 1; PB.menu_sel = 1; tick(1, 1, 0); CK(timer == 9); waiting = 0; tick(1, 1, 0); SAID("characters: the ball is in play"); SAID("player 2 is THE ACE (fewer_shots)");
    CK(PB.menu_i < 0 && timer == 5); SAID("ball save: player 2's is 5 s, the game's own 9 s and -4");
    m->seconds = 99; cd_levels(m, 2); CK(m->seconds == 30 && m->complete == 2);
    cd_levels(m, 1); CK(m->complete == 3);                        /* and back as written for the other */
    cd_count(AW_STARTED, 2, 1); cd_count(AW_WON, 2, 1);
    T = 135; tick(1, 1, 0); tick(0, 0, 0);

    /* a save of the character's: none of the game's own 2 s into the ball */
    cr_pick[1] = 3; up = 1; timer = 0; tick(1, 0, 1); tick(1, 1, 0); CK(!timer); T += 2.5; L[0] = 0; tick(1, 1, 0);
    CK(timer == 10); SAID("ball save: player 1's is 10 s, the game's own 0 s and +10"); timer = 0; tick(1, 1, 0); CK(!timer);

    CO.sc[1] = 1234567; CO.sc[2] = 500; L[0] = 0; cd_game_end(2, CO.sc);
    SAID("award MOST POINTS: PLAYER 1 with 1234567 as THE GUARD"); SAID("award MOST MODES WON: PLAYER 2 with 1 as THE ACE");
    SAID("award MOST MODES STARTED: ALL PLAYERS with 1"); SAID("award LONGEST BALL (SEC): PLAYER 1 with 20");
    CK(cd_next() && !strcmp(aw_q[0].count, "1,234,567") && cd_next() && cd_next() && cd_next() && !cd_next());
    cd_new_game(); CK(!cd_next() && cr_pick[1] == -1);
    puts("ok");
    return 0;
}
