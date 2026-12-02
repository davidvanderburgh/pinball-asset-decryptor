/* PAD-1796: drives tools/padvm/s1/s1_health.h (the Spike 1 health counts) on Linux, with libc standing in for the game
 * program's own calls and the clock in our hands.  Usage: harness <dir> [chain|raise]
 *
 *   (none)  switch bytes and node-board requests as the game hands them over, then the 60 s file
 *   chain   the game has its own SIGSEGV handler: a record sent by another program, then the game's handler runs
 *   raise   no game handler: a real SIGSEGV the program sent itself; the record, then the default kills it
 */
#define _GNU_SOURCE
#include <fcntl.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

struct ts { long s, ns; };
extern int g_clock(int clk, struct ts *t) __asm__("clock_gettime");
extern int g_open(const char *p, int fl, ...) __asm__("open");
extern int g_read(int fd, void *b, unsigned n) __asm__("read");
extern int g_write(int fd, const void *b, unsigned n) __asm__("write");
extern int g_close(int fd) __asm__("close");
extern int g_snprintf(char *s, unsigned n, const char *f, ...) __asm__("snprintf");

#define DIR "padvm/"
static int64_t fake_now = 1000;
static int64_t now_ms(void) { return fake_now; }
static void say(const char *s) { fprintf(stderr, "padvm: %s\n", s); }
static char line[256];
#define SAY(...) do { g_snprintf(line, sizeof line, __VA_ARGS__); say(line); } while (0)

#include "../tools/padvm/s1/s1_health.h"

static int game_handled;
static void game_handler(int sig) { (void)sig; game_handled++; }

static void tx(const unsigned char *m) { s1h_tx(m); }

int main(int argc, char **argv)
{
    if (argc < 2 || chdir(argv[1]) != 0) return 2;
    mkdir("padvm", 0777);
    const char *mode = argc > 2 ? argv[2] : "";
    FILE *f = fopen("padvm/pad_crash.log", "w");       /* two records from an earlier run */
    fputs("[crash] 2026-01-01 00:00:00 game pid 7: SIGSEGV, up 3 s\n  last switch edges:\n"
          "[crash] 2026-01-01 00:01:00 game pid 9: SIGABRT, up 5 s\n  last switch edges:\n", f);
    fclose(f);
    if (!strcmp(mode, "chain")) signal(SIGSEGV, game_handler);

    unsigned char was[8], b[8];
    memset(was, 0xFF, 8);
    s1h_inputs(8, was, was, 1);                       /* before the first frame: nothing counted */
    s1h_tick();                                       /* the first frame: counting starts */
    if (s1h_old_crashes != 2) { fprintf(stderr, "old crashes %d\n", s1h_old_crashes); return 1; }

    fake_now += 500;
    memcpy(b, was, 8); b[0] &= ~0x02;                 /* node 8, switch 1 closes (active low) */
    s1h_inputs(8, was, b, 0);                         /* the node's first read: no edge */
    s1h_inputs(8, was, b, 1);                         /* 8,1 on */
    s1h_inputs(8, b, was, 1);                         /* 8,1 off */
    memcpy(b, was, 8); b[1] &= ~0x01; b[7] &= ~0x80;  /* node 10: 10,8 and 10,63 at once */
    s1h_inputs(10, was, b, 1);

    /* [0x80|node][len = command + data][command][data] */
    unsigned char pulse[] = { 0x89, 10, 0x40, 2, 0, 0, 0, 0x30, 0x20, 0, 0, 0 };   /* power then an end: a pulse */
    unsigned char hold[] = { 0x89, 10, 0x40, 2, 0, 0, 0, 0x30, 0, 0, 0, 0 };       /* power, no end: a hold */
    unsigned char fire[] = { 0x8A, 2, 0x40, 5 };                                    /* the coil alone: a pulse */
    unsigned char odd[] = { 0x8A, 4, 0x40, 5, 1, 2 };                                /* neither shape: not a fire */
    unsigned char other[] = { 0x89, 2, 0x11, 2 };                                   /* a switch read */
    unsigned char reply[] = { 0x09, 2, 0x40, 2 };                                   /* no 0x80: not a request */
    fake_now += 250;
    tx(pulse); tx(pulse); tx(hold); tx(fire); tx(odd); tx(other); tx(reply);

    if (!strcmp(mode, "chain")) {
        fake_now += 2000;
        signal(SIGSEGV, game_handler);                /* the game puts its own back in front */
        s1h_tick();
        struct sigaction cur;
        sigaction(SIGSEGV, 0, &cur);
        if ((void *)cur.sa_sigaction != (void *)s1h_on_crash) { fprintf(stderr, "not back in front\n"); return 1; }
        siginfo_t si;
        memset(&si, 0, sizeof si);
        si.si_signo = SIGSEGV; si.si_code = SI_USER; si.si_pid = 4242;
        s1h_on_crash(SIGSEGV, &si, 0);
        if (game_handled != 1) { fprintf(stderr, "game handler ran %d times\n", game_handled); return 1; }
        return 0;
    }
    if (!strcmp(mode, "raise")) {
        raise(SIGSEGV);                               /* ours records it, then the default ends us */
        return 3;
    }
    fake_now = 1000 + S1H_EVERY_MS;                    /* a minute in: the file */
    s1h_tick();
    return 0;
}
