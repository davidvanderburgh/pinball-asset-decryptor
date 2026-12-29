/* s1_rec_harness.c - tools/padvm/s1/s1_rec.h (PAD-2689) on a Linux PC, in the folder it is run in: argv[1] names the case.
 * "card" is a machine with no padvm/ folder; dump/ and data/ stand in for its partitions. */
#include <fcntl.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#undef O_RDONLY
#undef O_WRONLY
#undef O_CREAT
#undef O_TRUNC
#undef O_APPEND
#define O_RDONLY 0
#define O_WRONLY 1
#define O_CREAT 0100
#define O_TRUNC 01000
#define O_APPEND 02000
#define DIR "padvm/"
struct ts { long s, ns; };
#define g_open open
#define g_write write
#define g_close close
#define g_snprintf snprintf
#define S1_REC 1
#define REC_DUMP "dump/padvm/"
#define REC_DATA "data/padvm/"
#define STUCK_MS 400
static int cut;
#define S1_POWER_LOSS() cut
static char klog_now[4096] = "<6>booted\n";
static int klog_read(char *b, int n) { int m = (int)strlen(klog_now); if (m > n) m = n; memcpy(b, klog_now, (size_t)m); return m; }
#define REC_KLOGCTL klog_read
#include "../tools/padvm/s1/s1_rec.h"
static int64_t now_ms(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return (int64_t)t.tv_sec * 1000 + t.tv_nsec / 1000000; }
static int healths;
static void s1h_write(void) { healths++; }
static char line[256];
static void say(const char *s) { if (s1_where() > 0) { rec_say(s); if (!rec_watching) rec_flush(1); return; } printf("rig: %s\n", s); }
#define SAY(...) do { snprintf(line, sizeof line, __VA_ARGS__); say(line); } while (0)

int main(int argc, char **argv)
{
    const char *k = argc > 1 ? argv[1] : "";
    unsigned char dark[16] = { 0 }, lit[16] = { 0, 1 };
    SAY("first words");
    printf("where %d\n", s1_where());
    if (!strcmp(k, "where")) return 0;
    rec_start();
    for (int i = 0; i < 20; i++) { rec_panel(lit, 16); usleep(16000); }
    if (!strcmp(k, "now")) { NOW("marked"); _exit(0); }          /* the power goes the moment it returns */
    if (!strcmp(k, "freeze")) {
        g_rec_lock(rec_mx); g_rec_lock(rec_fmx);                 /* frozen holding both locks: the watcher still tells */
        usleep(900000);
        _exit(0);
    }
    if (!strcmp(k, "events")) {
        rec_panel(dark, 16);
        strcat(klog_now, "<6>ftdi attached\n");
        for (int i = 0; i < 75; i++) { rec_panel(dark, 16); usleep(16000); }
        strcat(klog_now, "<6>ftdi gone\n");
        cut = 1;
        for (int i = 0; i < 75; i++) { rec_panel(dark, 16); usleep(16000); }
        _exit(0);
    }
    return 1;
}
