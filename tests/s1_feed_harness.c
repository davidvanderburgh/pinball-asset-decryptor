/* PAD-2575: drives tools/padvm/s1/s1_scorefeed.h on Linux: the machine's own code against a real pseudo terminal, with
 * the game's calls and the clock in our hands.
 *
 * Usage: harness word word ...
 *   plug       a new adapter            pull       it is pulled out         fill   its buffer is full, nobody reads
 *   s=1,2,3    the players' scores      over       the game's end           t<ms>  time passes, a frame every 16 ms
 *   read       what came out of the adapter        port       is the port open
 *   start      a game starts            mode=X     its custom mode X runs, "mode=" none (S1_FEED_LIVE)
 */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <pty.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <termios.h>
#include <unistd.h>

#define S1_SLUG "test"
#ifndef S1_SCORE32
#define S1_SCORE32 0
#endif
#define S1_FEED_GAME "Test Game LE 1.00"
#define S1_FEED_PORT "test_le 1.00"
static char tty_path[64] = "/dev/no-adapter-here";
#define S1_FEED_TTY tty_path
#define g_open open
#define g_write write
#define g_read(f, b, n) (int)read(f, b, n)
#define g_close close
#define g_snprintf snprintf
static char line[256];           /* the runtime's own name: a local that hides it writes through a wild pointer (PAD-2669) */
#define SAY(...) do { snprintf(line, sizeof line, __VA_ARGS__); puts(line); } while (0)
static int64_t fake_now = 1000;
static int64_t now_ms(void) { return fake_now; }
#ifndef S1_FEED_LIVE
#define S1_FEED_LIVE 0
#endif
#include "s1_scorefeed.h"

static unsigned long long scores[8];
static unsigned players = 1;
unsigned char g_feed_players(void) { return (unsigned char)players; }
#if S1_SCORE32
unsigned long g_feed_score(unsigned char p) { return p >= 1 && p <= players ? (unsigned long)scores[p - 1] : 999999999ul; }
#else
unsigned long long g_feed_score(unsigned char p) { return p >= 1 && p <= players ? scores[p - 1] : 999999999ull; }
#endif

#if S1_FEED_LIVE
static unsigned char up = 1;
unsigned char g_feed_up(void) { return up; }
#endif

int main(int argc, char **argv)
{
    int i, m = -1, s = -1;
    char buf[8192];
    for (i = 1; i < argc; i++) {
        char *a = argv[i];
        if (!strcmp(a, "plug")) {
            struct termios t;
            if (openpty(&m, &s, tty_path, 0, 0)) return 3;
            tcgetattr(s, &t);
            cfmakeraw(&t);
            tcsetattr(s, TCSANOW, &t);
            fcntl(m, F_SETFL, O_NONBLOCK);
        } else if (!strcmp(a, "pull")) { close(m); close(s); m = s = -1;
        } else if (!strcmp(a, "fill")) {
            memset(buf, 'x', 64);
            fcntl(s, F_SETFL, O_NONBLOCK);
            while (write(s, buf, 1) == 1) { }
        } else if (!strncmp(a, "s=", 2)) {
            char *p = a + 2;
            for (players = 0; *p; p += *p == ',') scores[players++] = strtoull(p, &p, 10);
        }
#if S1_FEED_LIVE
        else if (!strcmp(a, "over")) { feed_live_end(); feed_game_end(); }
        else if (!strcmp(a, "start")) feed_live_start();
        else if (!strncmp(a, "mode=", 5)) feed_l_mode = a[5] ? a + 5 : 0;
        else if (!strncmp(a, "ended=", 6)) {                 /* PAD-2750: ended=<player> <won> <points> <mode> */
            unsigned pl = 0; int won = 0, at = 0; unsigned long long pts = 0;
            sscanf(a + 6, "%u %d %llu %n", &pl, &won, &pts, &at);
            feed_live_ended(a + 6 + at, pl, won, pts);
        }
#endif
#if S1_NAMES
        else if (!strncmp(a, "hear=", 5)) { if (write(m, a + 5, strlen(a + 5)) < 0) return 4; }   /* PAD-2736: the relay's bytes */
        else if (!strncmp(a, "up=", 3)) up = (unsigned char)atoi(a + 3);
        else if (!strncmp(a, "named=", 6)) hear_named = atoi(a + 6);
        else if (!strcmp(a, "levels")) printf("LEVELS %d %d %d %d\n", hear_level(0), hear_level(1), hear_level(2), hear_level(3));
        else if (!strcmp(a, "banner")) printf("BANNER %s\n", hear_ban ? hear_s.name[hear_ban - 1] : "");
#endif
        else if (!strcmp(a, "over")) feed_game_end();
        else if (!strcmp(a, "read")) {
            int n = 0, got;
            while (n < (int)sizeof buf - 1 && (got = (int)read(m, buf + n, sizeof buf - 1 - (size_t)n)) > 0) { n += got; usleep(2000); }
            printf("OUT ");
            if (n > 0) fwrite(buf, 1, (size_t)n, stdout);
            printf("<\n");
        } else if (!strcmp(a, "port")) printf("PORT %s\n", feed_fd >= 0 ? "open" : "shut");
        else if (*a == 't') { int64_t end = fake_now + atoi(a + 1); while (fake_now < end) { fake_now += 16; feed_tick(); } }
        else return 2;
    }
    return 0;
}
