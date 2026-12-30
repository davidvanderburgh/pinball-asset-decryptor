/* PAD-2101: tools/jjp_emu/jjp_feed.c alone, around a fake game.
 *
 *   jjp_feed_harness <mode folder> <script>
 *
 * The folder holds scorefeed.cfg.  The script, one step a line, runs the game's hooks as the game would:
 *   start | ball <player> | players <n> | score <player> <points> | scorehook | ballend | attract | diag | zero | left <n>
 *   | sleep <ms> | noattract (before anything: the title has no attract list, so the state says it) | state <n>
 *   | inplay <0|1> | result <player> <points> <won> <ms> <mode> (PAD-2293: a mode ended) | nocount <the same>
 *   | modes [<name>|<name>...] (PAD-2633: the host's modes that run now)
 *   | names <1|plain> (before anything, PAD-2467: this host shows and speaks the names; what it would is on stdout)
 *   | takelevels (before anything, PAD-2690: the card has the Handicap option) | named: each player's level and whether one
 *   may still come, on stdout
 *   | chat (PAD-2580, after the first step that is not a setting: this host can take a vote; what it does is on stdout)
 * At its end it waits till every report and event was sent (or 40 s).  Log lines go to stderr. */
#define _GNU_SOURCE
#include <pthread.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#include <errno.h>

static void lg(const char *fmt, ...)
{
    va_list ap; va_start(ap, fmt);
    fprintf(stderr, "[jjpmodes] "); vfprintf(stderr, fmt, ap); fputc('\n', stderr);
    va_end(ap);
}
static long now_ms(void)
{
    struct timespec ts; clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts.tv_sec * 1000L + ts.tv_nsec / 1000000L;
}

static int g_players = 1, g_up = 1, g_state = 2, g_inplay;
static long long g_score[5];
static long long f_score(int p) { return p >= 1 && p <= 4 ? g_score[p] : 0; }
static int f_up(void) { return g_up; }
static int f_players(void) { return g_players; }
static int f_state(void) { return g_state; }
static int f_inplay(void) { return g_inplay; }
static int g_left = 2;                      /* balls left after this one, for the player up */
static int f_left(void) { return g_left; }
static int g_balls = 1;                      /* PAD-2529: balls in play */
static int f_balls(void) { return g_balls; }
static void *sym(const char *name)
{
    if (!strcmp(name, "_Z28mb_get_logical_balls_in_playv")) return (void *)f_balls;
    if (!strcmp(name, "_Z22score_get_player_scorei")) return (void *)f_score;
    if (!strcmp(name, "_Z23game_flow_get_player_upv")) return (void *)f_up;
    if (!strcmp(name, "_Z25game_flow_get_num_playersv")) return (void *)f_players;
    if (!strcmp(name, "_Z14jjpe_state_getv")) return (void *)f_state;
    if (!strcmp(name, "_Z26game_flow_get_ball_in_playv")) return (void *)f_inplay;
    if (!strcmp(name, "_Z34game_flow_get_balls_left_player_upv")) return (void *)f_left;
    return NULL;
}

static int no_attract;
#define NH 12
static struct { const char *hook; int (*fn)(void *); } hooks[NH];
static int nh;
static int hook_add(const char *hook, void *fn, const char *name)
{
    if (no_attract && !strcmp(hook, "HookAttractModeStart_")) { lg("hooks: this game has no %s list", hook); return 0; }
    if (nh < NH) { hooks[nh].hook = hook; hooks[nh].fn = (int (*)(void *))fn; nh++; }
    lg("hooks: %s on %s", name, hook);
    return 1;
}
static int feed_hook_ready(const char *hook) { (void)hook; return 1; }
static void run(const char *hook)
{
    for (int i = 0; i < nh; i++) if (!strcmp(hooks[i].hook, hook)) hooks[i].fn(NULL);
}
static char g_type[32] = "standard", g_chal[64];
static void feed_game_type(char *type, size_t tcap, char *chal, size_t ccap)
{
    snprintf(type, tcap, "%s", g_type);
    snprintf(chal, ccap, "%s", g_chal);
}

#include "weekly_harness.h"                                  /* PAD-2629 */
#include "../tools/jjp_emu/jjp_feed.c"

/* PAD-2467: a host's frame loop and its voice loader */
static int voice_here(int player, unsigned rev, const unsigned char *wav, unsigned len)
{
    unsigned at = 0, n = nm_wave(wav, len, &at);
    printf("HERE %d %u %u\n", player, rev, n); fflush(stdout);
    return n != 0;
}
static volatile int g_busy;
static void *frames(void *x)
{
    int on = 0;
    for (;;) {
        struct names_do d;
        names_step(g_busy, &d);
        if (d.player && d.player != on) printf("BANNER %d %s\n", d.player, d.name);
        if (!d.player && on) printf("BANNER off\n");
        on = d.player;
        if (d.speak) printf("VOICE %d %u\n", d.speak, d.rev);
        fflush(stdout);
        usleep(16000);
    }
    return x;
}

/* PAD-2580: a host of pad_chat.h: one mode of its own, points and its lights; the first try is always too early */
static int g_tried;
static void c_can(void)
{
    chat_can("mode 0", "GOLD RUSH");
    chat_can("award points", "");
    chat_can("handicap lights", "");
}
static int c_act(const char *act, const char **why)
{
    if (!g_tried++) { *why = "too early"; return 0; }
    printf("DID %s\n", act); fflush(stdout);
    return 1;
}
static int c_dark(int out) { printf("DARK %d\n", out); fflush(stdout); return 1; }
static void *chat_steps(void *x)
{
    for (;;) {
        int in = g_state == 5;
        chat_step(in, (unsigned)g_up, 1, g_score[g_up], g_busy);
        struct chat_view w;
        chat_look(&w);
        static char was[8];
        if (w.up && strcmp(was, w.s.state)) {
            snprintf(was, sizeof was, "%s", w.s.state);
            printf("SHOWS %s %u\n", was, w.s.n); fflush(stdout);
        }
        usleep(20000);
    }
    return x;
}

int main(int argc, char **argv)
{
    if (argc < 3) return 2;
    FILE *f = fopen(argv[2], "r");
    if (!f) return 2;
    char line[256];
    int installed = 0;
    while (fgets(line, sizeof line, f)) {
        char w[32] = ""; long long a = 0, b = 0;
        int n = sscanf(line, "%31s %lld %lld", w, &a, &b);
        if (n < 1 || w[0] == '#') continue;
        if (!strcmp(w, "noattract")) { no_attract = 1; continue; }
        if (!strcmp(w, "type")) { sscanf(line, "type %31s %63[^\n]", g_type, g_chal); continue; }
        if (!strcmp(w, "names")) {
            pthread_t t;
            static char ask[32];
            sscanf(line, "names %31s", ask);
            names_on(ask, 1, 1);
            names_voice_here = voice_here;
            pthread_create(&t, NULL, frames, NULL);
            continue;
        }
        if (!strcmp(w, "takelevels")) { names_take_levels(1); continue; }
        if (!strcmp(w, "named")) {
            printf("LEVELS %d %d %d %d waiting %d\n", names_level(1), names_level(2), names_level(3), names_level(4), names_waiting());
            fflush(stdout);
            continue;
        }
        if (!strcmp(w, "busy")) { g_busy = (int)a; continue; }
        if (!installed && (!strcmp(w, "shift") || !strcmp(w, "unset"))) { wkh_step(line); continue; }
        if (!installed) { snprintf(wk_file, sizeof wk_file, "%s/kept/weekly.board", argv[1]); wk_menu_open = wkh_menu_open;
                          feed_install(argv[1]); installed = 1; if (!feed.armed) return 3; }
        if (!strcmp(w, "chat")) {
            pthread_t t;
            chat_host.can = c_can; chat_host.act = c_act; chat_host.dark = c_dark;
            printf("ON %d\n", chat_on()); fflush(stdout);
            pthread_create(&t, NULL, chat_steps, NULL);
            continue;
        }
        if (!strcmp(w, "modes")) {
            const char *on[16]; int k = 0;
            line[strcspn(line, "\n")] = 0;
            for (char *m = strtok(line[5] ? line + 6 : line + 5, "|"); m && k < 16; m = strtok(NULL, "|")) on[k++] = m;
            feed_modes(on, k);
            continue;
        }
        if (wkh_step(line)) continue;                       /* PAD-2629 */
        if (!strcmp(w, "start")) { memset(g_score, 0, sizeof g_score); g_up = 1; g_players = 1; g_state = 5; run("HookGameStart_"); }
        else if (!strcmp(w, "players")) g_players = (int)a;
        else if (!strcmp(w, "ball")) { g_up = (int)a; g_inplay = 1; g_state = 5; run("HookBallStart_"); }
        else if (!strcmp(w, "score")) g_score[a] = b;
        else if (!strcmp(w, "scorehook")) run("HookScore_");
        else if (!strcmp(w, "ballend")) { g_inplay = 0; run("HookBallEndFinish_"); }
        else if (!strcmp(w, "attract")) { g_inplay = 0; g_state = 2; run("HookAttractModeStart_"); }
        else if (!strcmp(w, "state")) g_state = (int)a;
        else if (!strcmp(w, "inplay")) g_inplay = (int)a;
        else if (!strcmp(w, "left")) g_left = (int)a;
        else if (!strcmp(w, "diag")) run("HookDiagStart_");
        else if (!strcmp(w, "result") || !strcmp(w, "nocount")) {
            int p = 0, won = 0; long long pts = 0; long ms = 0; char name[64] = "";
            sscanf(line, "%*s %d %lld %d %ld %63[^\n]", &p, &pts, &won, &ms, name);
            feed_board_result(name, 48, p, pts, won, ms, w[0] == 'n' ? "the player has a handicap" : NULL);
        }
        else if (!strcmp(w, "zero")) memset(g_score, 0, sizeof g_score);
        else if (!strcmp(w, "balls")) g_balls = (int)a;
        else if (!strcmp(w, "tilt")) run("HookTilt_");
        else if (!strcmp(w, "play")) {                      /* a game's sound, by its name */
            char name[96] = "";
            sscanf(line, "play %95s", name);
            if (jl_is_jackpot(name)) jl_jackpot();
        }
        else if (!strcmp(w, "sleep")) usleep((useconds_t)(a * 1000));
    }
    fclose(f);
    for (int t = 0; t < 400; t++) {             /* the queue empties, and the last post is answered */
        pthread_mutex_lock(&feed_qmu);
        int empty = feed.head == feed.tail;
        pthread_mutex_unlock(&feed_qmu);
        if (empty) break;
        usleep(100000);
    }
    usleep(1500000);
    return 0;
}
