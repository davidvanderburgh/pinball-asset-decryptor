/* PAD-2120: tools/padvm/pb_feed.h (with the jjp_feed.c it includes) alone, around a fake FreeWPC game.
 *
 *   pb_feed_harness <vm folder> <script>
 *
 * The folder holds scorefeed.cfg.  The script, one step a line, sets what pm_tick reads and ticks:
 *   tick <in_game> <in_tilt> <in_bonus> <player_up> <ball_up> <valid_playfield> | score <player> <points>
 *   | sleep <ms> | modes [<name>|<name>...] (PAD-2633: the modes that run now)
 * At its end it waits till every report and event was sent (or 40 s).  Log lines go to stderr. */
#define _GNU_SOURCE
#include <pthread.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#include <errno.h>

static void say(const char *fmt, ...)
{
    va_list ap; va_start(ap, fmt);
    fprintf(stderr, "[pinprog] "); vfprintf(stderr, fmt, ap); fputc('\n', stderr);
    va_end(ap);
}
static double now_s(void)
{
    struct timespec ts; clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts.tv_sec + ts.tv_nsec / 1e9;
}

static volatile uint8_t g_balls = 1;         /* PAD-2529: balls in play */
/* pbmodes.h's PM, as much of it as the feed reads */
static uint8_t g_up, g_scores[4 * 5];
static struct { volatile uint8_t *player_up, *scores; int bps; volatile uint8_t *live_balls; const char *dir; } PM = { &g_up, g_scores, 5, &g_balls, "." };
static struct { int game, players; } CO;                   /* PAD-2137: pbmodes.h's co-op game (none here) */
static struct { int game, open; } PR;                            /* PAD-2132: pbmodes.h's practice game (none here) */
static const char *gt_playing(void) { return NULL; }         /* PAD-2367: pbtypes.h's game type (none here) */
static struct { int cp_game, open; } PL;                         /* PAD-2131: pbmodes.h's competition game (none here) */
static long pm_player_score(int up)
{
    long v = 0;
    for (int i = 0; i < PM.bps; i++) {
        uint8_t b = PM.scores[(up - 1) * PM.bps + i];
        v = v * 100 + (b >> 4) * 10 + (b & 15);
    }
    return v;
}
static void set_score(int up, long v)                       /* the game's BCD, big end first */
{
    for (int i = PM.bps - 1; i >= 0; i--, v /= 100)
        g_scores[(up - 1) * PM.bps + i] = (uint8_t)(((v % 100) / 10) << 4 | (v % 10));
}

static struct { int week; } PA;                              /* PAD-2629: pbmodes.h's attract items */
#include "weekly_harness.h"
#include "../tools/padvm/pb_feed.h"

int main(int argc, char **argv)
{
    if (argc < 3) return 2;
    if (!pbf_wanted(argv[1])) { say("no scorefeed.cfg"); return 3; }
    PM.dir = argv[1];
    int armed = 0;
    FILE *f = fopen(argv[2], "r");
    if (!f) return 2;
    char ln[200];
    while (fgets(ln, sizeof ln, f)) {
        int g, t, bo, up, bu, pf, p;
        long v;
        if (!armed && (!strncmp(ln, "shift", 5) || !strncmp(ln, "unset", 5))) { wkh_step(ln); continue; }
        if (!armed) { pb_feed_arm(argv[1]); armed = 1; }
        if (sscanf(ln, "tick %d %d %d %d %d %d", &g, &t, &bo, &up, &bu, &pf) == 6) {
            g_up = (uint8_t)up;
            pb_feed_tick(g, t, bo, up, bu, pf);
        } else if (sscanf(ln, "score %d %ld", &p, &v) == 2) set_score(p, v);
        else if (!strncmp(ln, "modes", 5)) {
            const char *on[16]; int k = 0;
            ln[strcspn(ln, "\n")] = 0;
            for (char *m = strtok(ln[5] ? ln + 6 : ln + 5, "|"); m && k < 16; m = strtok(NULL, "|")) on[k++] = m;
            pb_feed_modes(on, k);
        }
        else if (wkh_step(ln)) PR.open = wkh_menu;
        else if (!strncmp(ln, "result ", 7)) {               /* PAD-2293: a mode ended */
            char name[64] = ""; int won = 0; long ms = 0;
            sscanf(ln, "result %d %ld %d %ld %63[^\n]", &p, &v, &won, &ms, name);
            feed_board_result(name, sizeof name, p, v, won, ms, NULL);
        } else if (sscanf(ln, "balls %ld", &v) == 1) g_balls = (uint8_t)v;
        else if (!strncmp(ln, "load ", 5)) {                 /* PAD-2529: load <chunk> <path>, play <chunk> */
            char path[200] = "";
            sscanf(ln, "load %ld %199s", &v, path);
            pbf_wav((void *)(intptr_t)v, path);
        } else if (sscanf(ln, "play %ld", &v) == 1) pbf_play((void *)(intptr_t)v);
        else if (sscanf(ln, "sleep %ld", &v) == 1) usleep((useconds_t)v * 1000);
    }
    fclose(f);
    for (int i = 0; i < 400; i++) {
        pthread_mutex_lock(&feed_qmu);
        int left = feed.head != feed.tail;
        pthread_mutex_unlock(&feed_qmu);
        if (!left) break;
        usleep(100000);
    }
    usleep(300000);                                          /* the one being posted */
    return 0;
}
