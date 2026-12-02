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

#define PB 7
#define IN(...) do { static const unsigned char b_[] = { __VA_ARGS__ }; ph_any_in(PB, b_, (long)sizeof b_); } while (0)
#define OUT(...) do { static const unsigned char b_[] = { __VA_ARGS__ }; ph_any_out(PB, b_, sizeof b_); } while (0)

/* argv[2] "pb": Pinball Brothers' own I/O board, frames as tools/pbio_emu/pbioboard.py sends and takes them */
static void pb(void)
{
    IN(0x54, 0x31, 0x05, 0x01);                   /* before the game's first write: which board is not known yet */
    OUT(0xA2, 0x00);                              /* firmware version: a frame, so Pinball Brothers' board */
    OUT(0xA3, 0x53, 0x2A, 0xA3, 0x53, 0x2B);      /* read switches 42 and 43 */
    IN(0x52, 0x00, 0x53, 0x33, 0x01, 0x53, 0x33, 0x00);   /* an ACK; 42 made, 43 open */
    IN(0x54, 0x31, 0x2A, 0x01);                   /* 42 made already: no edge */
    IN(0x54, 0x31, 0x2B, 0x01);                   /* 43: an edge */
    OUT(0xA5, 0x57, 0x25, 0x10, 0xFF);            /* rule: switch 37 fires coil 0x10 */
    OUT(0xA5, 0x57, 0x27, 0x11, 0x12);            /* rule: switch 39 fires coils 0x11 and 0x12 */
    OUT(0xA9, 0x4E, 0x01, 100, 20, 0, 0, 0, 5);   /* coil 1 pulsed */
    OUT(0xA9, 0x4E, 0x01, 100, 20, 0, 0, 0, 0);   /* coil 1 configured: no fire */
    OUT(0xA9, 0x4E, 0x02, 100, 20, 30, 0, 0, 7);  /* coil 2 held on */
    OUT(0xA3, 0x4A, 0x02, 0xA3, 0x4B, 0x02);      /* coil 2 started again (counted, as the board counts it), stopped */
    OUT(0xA0, 0x4E, 0x0A, 0x03);                  /* the long form, split over two writes: coil 3 pulsed */
    OUT(100, 20, 0, 0, 0, 5);
    IN(0x54, 0x31);                               /* switch 37 made, the frame split over two reads */
    IN(0x25, 0x01);
    IN(0x54, 0x31, 0x25, 0x00, 0x54, 0x31, 0x27, 0x01, 0x54, 0x31, 0x27, 0x00);
    IN(0x54, 0x31, 0x25, 0x01);
}

int main(int argc, char **argv)
{
    ph_init(argc > 1 ? argv[1] : ".");
    if (argc > 2 && !strcmp(argv[2], "pb")) {
        pb();
        pthread_mutex_lock(&ph_mx);
        ph_write();
        pthread_mutex_unlock(&ph_mx);
        return 0;
    }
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
