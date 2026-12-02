/* PAD-1796: tools/padvm/padvm_health.h on its own, fed FAST lines as the Barrels of Fun runtime hands them over.
 * argv[1]: the folder for pad_health.log and pad_crash.log.  Prints nothing; the test reads the files. */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <pthread.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

static void say(const char *fmt, ...)
{
    va_list ap;
    va_start(ap, fmt);
    vfprintf(stderr, fmt, ap);
    va_end(ap);
    fputc('\n', stderr);
}

static double now_s(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec + t.tv_nsec / 1e9;
}

#include "../tools/padvm/padvm_health.h"

#define NET 5
#define BICS 6
static void in(int fd, const char *s) { ph_in(fd, s, (long)strlen(s)); }
static void out(int fd, const char *s) { ph_out(fd, s, strlen(s)); }

int main(int argc, char **argv)
{
    ph_init(argc > 1 ? argv[1] : ".");
    out(NET, "SL:4A,02,00,00\r");                  /* switch 0x4A reversed */
    in(NET, "ID:NET FP-CPU-2000  02.26\rSA:68,0000000000000000000600\r");   /* 0x49, 0x4A physically closed */
    in(NET, "-L:49\r");                           /* 0x49 already active: no edge */
    in(NET, "-L:4A\r");                           /* 0x4A was closed but reversed (inactive): an edge */
    in(BICS, "-L:0\r\n");                         /* a BICS board's own index: not switch 0 */
    out(NET, "DL:10,01,38,10,0A,FF,00,00,00\r");  /* a slingshot's rule on switch 0x38, live at once */
    out(NET, "DL:20,81,19,10,0A,FF\r");          /* a pop: its rule off (trigger 81) until TL:0 */
    out(NET, "DL:20,81,3B");                      /* ...pointed at 0x3B, the line split over two writes */
    out(NET, ",10,0A,FF\rTL:20,00\r");
    out(NET, "TL:03,01\rTL:03,01\rTL:1E,03\rTL:1E,03\rTL:1E,02\rTL:1E,03\r");
    in(NET, "-L:38\r/L:38\r-L:3");                /* a switch line split over two reads */
    in(NET, "B\r/L:3B\r");
    in(NET, "-L:38\r-L:38\r");                    /* the same level twice: one edge */
    out(NET, "TL:10,02\r");                       /* the sling switched off: its switch fires nothing */
    in(NET, "/L:38\r-L:38\r");
    pthread_mutex_lock(&ph_mx);
    ph_write();
    pthread_mutex_unlock(&ph_mx);
    siginfo_t si;
    memset(&si, 0, sizeof si);
    si.si_code = 0;                               /* SI_USER: sent */
    si.si_pid = 4242;
    ph_crash_rec(SIGSEGV, &si, NULL);
    return 0;
}
