/* PAD-2519: drives plugins/cgc/padrules_page.h, the settings page on a Chicago Gaming or Pedretti machine, on Linux: the
 * machine's own code with stand-ins for the game's switches, its menu and the clock.  cgr_title.h and padrules_data.h are
 * the ones the build writes; pad_settings.cfg is the one beside this program, as on the machine.
 *
 * Usage: harness word word ...
 *   t<ms>      time passes, a tick every 16 ms        L+ L- R+ R-   a flipper button
 *   menu nomenu   the game's own menu is up, or not   game end      a game starts, ends
 *   show       the page: OPEN row value | closed      lv            the values the modes play with, and co-op
 *   named=<h>  PAD-2690, built with -DNAMED: the handicap that came with player 1's name
 *   frame      the game shows its picture 7: the picture shown for it (99 = the page's own)   noroom   the page gets none
 *   paint=<file>  the page over a grey 1280 x 800 RGB565 picture
 */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <fcntl.h>
#include <pthread.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <time.h>
#include <unistd.h>
#include "cgr_title.h"

static uint64_t fake_now = 1000;
static int fake_clock(clockid_t c, struct timespec *t)
{ (void)c; t->tv_sec = (time_t)(fake_now / 1000); t->tv_nsec = (long)(fake_now % 1000) * 1000000; return 0; }

static uint32_t prh_ms(void) { return (uint32_t)fake_now; }
static int prh_player(void) { return 0; }
static int prh_players(void) { return 4; }
static int prh_ball(void) { return 1; }
static int prh_balls(void) { return 3; }
static uint64_t prh_score(void) { return 0; }
static void prh_award(uint32_t p) { (void)p; }
static void prh_lamp(int i, int on, uint32_t rgb) { (void)i; (void)on; (void)rgb; }
static void prh_coil(int i, int ms) { (void)i; (void)ms; }
static void prh_hold(int i, int on) { (void)i; (void)on; }
static void prh_sound(int i) { (void)i; }
static int prh_ball_save(int s) { (void)s; return 1; }
static int prh_busy(void) { return 0; }
static void prh_say(const char *l) { fprintf(stderr, "%s\n", l); }
static void cgr_log(const char *l) { fprintf(stderr, "%s\n", l); }
#define PR_HOST_LEVELS
struct pr_lrow;
static const struct pr_lrow *prh_levels(int i);
static int prh_coop(void);
static int prh_idle(void);
static int prh_cvd(void);
#include "padrules.h"
#include "padrules_data.h"

static int down[2], menu, in_game, noroom;
static int cgr_flipper(int id) { return id == PR_PAGE.left ? down[0] : id == PR_PAGE.right ? down[1] : 0; }
static int cgr_menu_up(void) { return menu; }
#define CGR_PAGE PR_PAGE
#define CGR_DATA PR_DATA
#ifdef NAMED
#define PG_NAMED
#endif
#define clock_gettime fake_clock
#include "padrules_page.h"
#ifdef NAMED
#include "padrules_votes.h"
struct pad_votes pad_votes;
static void pv_unpay(uint32_t p) { (void)p; }
#define PV_HOST
#include "padrules_votes.h"
#endif

int main(int argc, char **argv)
{
    pg_init();
    pr_init(&PR_DATA);
    for (int a = 1; a < argc; a++) {
        const char *w = argv[a];
        if (w[0] == 't') {
            for (int ms = atoi(w + 1); ms > 0; ms -= 16) { fake_now += ms < 16 ? ms : 16; cgp_tick(in_game); }
        } else if ((w[0] == 'L' || w[0] == 'R') && (w[1] == '+' || w[1] == '-')) {
            down[w[0] == 'R'] = w[1] == '+';
            cgp_tick(in_game);
        } else if (!strcmp(w, "menu") || !strcmp(w, "nomenu")) { menu = w[0] == 'm'; cgp_tick(in_game); }
        else if (!strcmp(w, "game")) { in_game = 1; pg_game_start(); cgp_tick(1); }
#ifdef NAMED
        else if (!strncmp(w, "named=", 6)) pad_votes.level[0] = (signed char)atoi(w + 6);
#endif
        else if (!strcmp(w, "end")) { in_game = 0; cgp_tick(0); }
        else if (!strcmp(w, "show")) {
            char h[32], v[32];
            if (!PG.open) { puts("closed"); continue; }
            pg_heading(PG.row, h, sizeof h);
            pg_value(pg_key(PG.row), PG.v[pg_key(PG.row)], v, sizeof v);
            printf("OPEN %s  %d/%d = %s\n", h, PG.row + 1, pg_rows(), v);
        } else if (!strcmp(w, "lv")) {
            const struct pr_lrow *r = pr_lrow(0);
            if (r) printf("lv %d %d %d %d\n", r->seconds, r->complete, r->start_count, r->ball_save);
            else puts("lv as written");
            printf("coop %d\n", prh_coop());
        } else if (!strcmp(w, "idle")) printf("idle %d cvd %d\n", prh_idle(), prh_cvd());
        else if (!strncmp(w, "paint=", 6)) {
            static uint16_t lcd[800][1280];
            FILE *f = fopen(w + 6, "wb");
            for (int i = 0; i < 1280 * 800; i++) lcd[i / 1280][i % 1280] = 0x8410;
            cgp_paint((uint8_t *)lcd, sizeof lcd[0], 1280, 800, 1);
            fwrite(lcd, 1, sizeof lcd, f);
            fclose(f);
        } else if (!strcmp(w, "frame")) {
            static uint16_t game[800][1280], own[800][1280];
            static int n;
            for (int i = 0; i < 1280 * 800; i++) game[i / 1280][i % 1280] = 0x8410;
            if (!n++ && !noroom) {
                cgp_own.p = (uint8_t *)own; cgp_own.id = 99; cgp_own.pitch = sizeof own[0]; cgp_own.w = 1280; cgp_own.h = 800;
            }
            printf("shown %u", cgp_show(-1, 7, (uint8_t *)game, sizeof game[0], 1280, 800));
            printf(" %s\n", own[799][1279] == 0x8410 ? "whole" : "part");
        } else if (!strcmp(w, "noroom")) noroom = 1;
        else return 2;
    }
    usleep(20000);                            /* the thread that syncs the file */
    return 0;
}
