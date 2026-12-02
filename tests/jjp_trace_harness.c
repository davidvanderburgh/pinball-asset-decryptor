/* PAD-1805: tools/jjp_emu/jjp_trace.c alone, around a fake game.
 *
 *   jjp_trace_harness <script> <trace file>
 *
 * The script, one event a line, in time order:  <ms> sw <idx> <0|1>
 * | <ms> state <n> | <ms> ball <0|1> | <ms> score <player> <points>
 * | <ms> up <player> | <ms> hook <attract state> | <ms> end.  The recorder samples every 2 ms, as on the
 * machine; its log lines go to stderr. */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <signal.h>
#include <sys/resource.h>
#include <link.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <time.h>
#include <unistd.h>

static long fake_ms;
static char moddir[512] = "/nonexistent";
static void lg(const char *fmt, ...)
{
    fprintf(stderr, "[jjpmodes %ld.%03ld] ", fake_ms / 1000, fake_ms % 1000);
    va_list ap; va_start(ap, fmt); vfprintf(stderr, fmt, ap); va_end(ap);
    fputc('\n', stderr);
}
static long now_ms(void) { return fake_ms; }
static void *sym(const char *name) { (void)name; return NULL; }
static int ingame_state = 5;                    /* jjpmodes.c's: the ball-in-play state */
static volatile int attract_st = -1;            /* jjpmodes.c's: the attract state ... */
static volatile int attract_hooked;             /* ... once the game's attract hook has fired */

static int guards;
static void crashes_guard(void) { guards++; }  /* jjpmodes.c's */
#define JJP_TRACE_TEST
#include "../tools/jjp_emu/jjp_trace.c"

#define NSW 40
static uint8_t objs[NSW][104];
#define NCO 8
static uint8_t cobjs[NCO][0x40];
static char cnames[NCO][16];
static void *ctable[NCO];
static char names[NSW][16];
static void *table[NSW];
static int g_state = 2, g_ball, g_up = 1;
static long long g_score[5];
static int f_state(void) { return g_state; }
static int f_ball(void) { return g_ball; }
static int f_up(void) { return g_up; }
static long long f_score(int p) { return p >= 1 && p <= 4 ? g_score[p] : 0; }

int main(int argc, char **argv)
{
    if (argc < 3) return 2;
    snprintf(tr_path, sizeof tr_path, "%s", argv[2]);
    for (int i = 1; i < NSW; i++) {               /* entry 0 is the NULL switch, as on Wonka */
        snprintf(names[i], sizeof names[i], "sw_%02d", i);
        *(char **)(objs[i] + 8) = names[i];
        objs[i][60] = (uint8_t)(i / 8); objs[i][61] = (uint8_t)(1u << (i % 8));
        if (i == 5) *(uint32_t *)(objs[i] + 0x24) = 0x2;   /* an inverted opto */
        table[i] = objs[i];
    }
    tr_table = table; tr_n = NSW;
    for (int i = 0; i < NCO; i++) {               /* PAD-1796: coils, +0x28 what each is doing */
        snprintf(cnames[i], sizeof cnames[i], i == 6 ? "Stepper Motor Drive #1" : "coil_%d", i);
        *(char **)(cobjs[i] + 8) = cnames[i];
        cobjs[i][36] = (uint8_t)(1 + i / 8); cobjs[i][37] = (uint8_t)(1u << (i % 8));
        ctable[i] = cobjs[i];
    }
    hl_coils = ctable; hl_nco = NCO;
    hl_classify();
    hl_paths();
    tr_state = f_state; tr_ball = f_ball; tr_up = f_up; tr_score = f_score;
    if (argc > 3) {                               /* the real reader: argv[3] is the modes folder */
        snprintf(moddir, sizeof moddir, "%s", argv[3]);
        tr_read_version();
    } else {
        snprintf(tr_title, sizeof tr_title, "Wonka"); snprintf(tr_ver, sizeof tr_ver, "03.03");
    }
    FILE *f = fopen(argv[1], "r");
    if (!f) return 2;
    char line[128];
    long end = -1;
    while (end < 0 && fgets(line, sizeof line, f)) {
        long at; char cmd[16]; int a = 0; long long b = 0;
        int n = sscanf(line, "%ld %15s %d %lld", &at, cmd, &a, &b);
        if (n < 2) continue;
        while (fake_ms < at) { tr_tick(fake_ms); fake_ms += 2; }
        if (!strcmp(cmd, "sw")) objs[a][62] = (uint8_t)b;
        else if (!strcmp(cmd, "state")) g_state = a;
        else if (!strcmp(cmd, "ball")) g_ball = a;
        else if (!strcmp(cmd, "score")) g_score[a] = b;
        else if (!strcmp(cmd, "up")) g_up = a;
        else if (!strcmp(cmd, "hook")) { attract_st = a; attract_hooked = 1; }
        else if (!strcmp(cmd, "coil")) cobjs[a][0x28] = (uint8_t)b;
        else if (!strcmp(cmd, "crash")) { siginfo_t si; memset(&si, 0, sizeof si); si.si_code = a ? 0 : 1;
            si.si_pid = a == 2 ? getpid() : 4242; hl_crash(a == 2 ? SIGABRT : SIGSEGV, &si, (void *)0x1234, "f", 4); }
        else if (!strcmp(cmd, "end")) end = at;
    }
    fclose(f);
    tr_close();
    hl_write(fake_ms);
    fprintf(stderr, "crash guard looks: %d\n", guards);
    return 0;
}
