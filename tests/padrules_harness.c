/* padrules_harness.c - drives tools/padvm/padrules.h (PAD-2162) from a script on stdin and prints every host call,
 * for tests/test_pad2162_padrules.py.  Build: gcc -I<dir with padrules_data.h> -Itools/padvm tests/padrules_harness.c
 *
 * Script lines:  t <ms> (clock, then a tick)   sw <id>   gs  bs  be  tilt  ge   p <player 0..3>   np <players>
 *                b <ball>   balls <n>   busy <0|1>   nosave   panel   cvd <preset> <rgb hex>   map <rgb hex>
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>

static uint32_t h_ms;
static int h_player, h_players = 1, h_ball, h_balls = 3, h_busy, h_nosave;
static uint64_t h_score[4];

static uint32_t prh_ms(void) { return h_ms; }
static int prh_player(void) { return h_player; }
static int prh_players(void) { return h_players; }
static int prh_ball(void) { return h_ball; }
static int prh_balls(void) { return h_balls; }
static uint64_t prh_score(void) { return h_score[h_player]; }
static void prh_award(uint32_t p) { h_score[h_player] += p; printf("award %u\n", p); }
static void prh_lamp(int id, int on, uint32_t rgb) { printf("lamp %d %d %06X\n", id, on, rgb); }
static void prh_coil(int id, int ms) { printf("coil %d %d\n", id, ms); }
static void prh_hold(int id, int on) { printf("hold %d %d\n", id, on); }
static void prh_sound(int id) { printf("sound %d\n", id); }
static int prh_ball_save(int s) { if (h_nosave) return 0; printf("save %d\n", s); return 1; }
static int prh_busy(void) { return h_busy; }
static void prh_timers(void) { printf("timers\n"); }
static void prh_say(const char *line) { printf("say %s\n", line); }

#define PR_HOST_TIMERS
#define PR_ENDED(i, player, won, points) printf("ended %d %d %d %lu\n", i, player, won, (unsigned long)(points))     /* PAD-2750 */
#include "padrules.h"
#include "padrules_data.h"

int main(void)
{
    char line[256];
    pr_init(&PR_DATA);
    while (fgets(line, sizeof line, stdin)) {
        char cmd[32] = "";
        long v = 0;
        if (sscanf(line, "%31s %ld", cmd, &v) < 1) continue;
        if (!strcmp(cmd, "t")) { h_ms = (uint32_t)v; pr_tick(); }
        else if (!strcmp(cmd, "sw")) pr_switch((int)v);
        else if (!strcmp(cmd, "gs")) { memset(h_score, 0, sizeof h_score); h_ball = 1; pr_game_start(); }
        else if (!strcmp(cmd, "bs")) pr_ball_start();
        else if (!strcmp(cmd, "be")) pr_ball_end();
        else if (!strcmp(cmd, "tilt")) pr_tilt();
        else if (!strcmp(cmd, "ge")) pr_game_end();
        else if (!strcmp(cmd, "p")) h_player = (int)v;
        else if (!strcmp(cmd, "np")) h_players = (int)v;
        else if (!strcmp(cmd, "b")) h_ball = (int)v;
        else if (!strcmp(cmd, "balls")) h_balls = (int)v;
        else if (!strcmp(cmd, "busy")) h_busy = (int)v;
        else if (!strcmp(cmd, "nosave")) h_nosave = 1;
        else if (!strcmp(cmd, "panel")) {
            const char *t = ""; uint32_t total = 0; int left = 0;
            int at = pr_panel(&t, &total, &left);
            printf("panel %d %s %u %d\n", at, t ? t : "", total, left);
        }
        else if (!strcmp(cmd, "cvd")) {
            unsigned rgb = 0;
            sscanf(line, "%*s %*d %x", &rgb);
            printf("%06X\n", pr_cvd(rgb, (int)v));
        }
        else if (!strcmp(cmd, "map")) {                 /* PAD-2635 */
            unsigned rgb = 0;
            sscanf(line, "%*s %x", &rgb);
            printf("map %06X\n", pr_lamp_map(0, rgb));
        }
        else if (!strcmp(cmd, "lit")) printf("lit %ld %d\n", v, pr_lamp_state((int)v));
        fflush(stdout);
    }
    return 0;
}
