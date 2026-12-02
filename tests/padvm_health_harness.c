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

#define SIN(...) do { static const unsigned char b_[] = { __VA_ARGS__ }; ph_spk_in(PB, b_, (long)sizeof b_); } while (0)
#define SOUT(...) do { static const unsigned char b_[] = { __VA_ARGS__ }; ph_spk_out(PB, b_, sizeof b_); } while (0)

/* argv[2] "warden": Spooky's Warden (Scooby-Doo, Beetlejuice ...), as tools/spooky_emu/spkwarden.py sends and takes it */
static void warden(void)
{
    SIN(0x3C, 0x01, 0x05);                        /* before the game's first write: which board is not known yet */
    SOUT(0x3E, 0x97);                             /* get hardware info: 0x3E first, so a Warden */
    SIN(0x3C, 0x97, 'W', 'A', 'R', 'D', 'E', 'N', 0x00);   /* the reply runs to its 0 byte */
    SOUT(0x3E, 0x98, 0x10, 0x3E, 0x98, 0x11);     /* get_switch_state 16 and 17 */
    SIN(0x3C, 0x98, 0x10, 0x01, 0x3C, 0x98, 0x11, 0x00);
    SIN(0x3C, 0x01, 0x10);                        /* 16 made already: no edge */
    SIN(0x3C, 0x01, 0x11);                        /* 17: an edge */
    SOUT(0x3E, 0x92, 0x0E, 0x14, 0x00);           /* 146: switch 14 fires coil 0x14 */
    SOUT(0x3E, 0x90, 0x2A, 0x15, 0x16, 0x2B);     /* 144: flipper button 42, its high coil 0x15 */
    SOUT(0x3E, 0x80, 0x3E, 0x3E);                 /* an LED whose args look like a message start: one message */
    SOUT(0x3E, 0x84, 0x03, 0x14);                 /* 132: coil 3 pulsed */
    SOUT(0x3E, 0x81, 0x04);                       /* 129: coil 4 held on */
    SOUT(0x3E, 0x83, 0x04, 0x40);                 /* 131 with a power: held already, the board fires nothing */
    SOUT(0x3E, 0x82, 0x04);                       /* 130: let go */
    SOUT(0x3E, 0x83, 0x04);                       /* 131 with a power, split over two writes: held on */
    SOUT(0x40);
    SOUT(0x3E, 0xBF, 0x05, 0x00, 0x00);           /* 191: coil 5 held for 0 ms */
    SOUT(0x3E, 0x83, 0x05, 0x40);                 /* its hold over already: held on again */
    SIN(0x3C, 0x01, 0x0E);                        /* 14 made: its rule fires */
    SIN(0x3C, 0x01, 0x2A);                        /* the flipper button: its coil fires */
    SIN(0x3C, 0xD4, 0x3C, 0x3C, 0x00, 0x0E);      /* a stepper reply whose byte looks like a start; 14 open */
    SOUT(0x3E, 0x93);                             /* 147: the rules cleared */
    SIN(0x3C, 0x01, 0x0E);                        /* 14 made: nothing fires */
}

/* argv[2] "pinotaur": Spooky's Pinotaur (Halloween, Ultraman), as tools/spooky_emu/spkpinotaur.py sends and takes it */
static void pinotaur(void)
{
    static unsigned char page[3 + 32], row[2 + 32];
    page[0] = 0x3C; page[1] = 0x2B; page[2] = 0xC1;   /* a half page: 32 args, every one like a message start */
    memset(page + 3, 0x3C, 32);
    row[0] = 0x3E; row[1] = 0x28;                     /* a row read back: 32 bytes like a message start */
    memset(row + 2, 0x3E, 32);
    SOUT(0x3C, 0x00, 0x81);                       /* system name: 0x3C first, so a Pinotaur */
    SIN(0x3E, 0x00, 'P', 'i', 'n', 'o', 't', 'a', 'u', 'r', 0x00);
    SOUT(0x3C, 0x58, 0x83, 0x10);                 /* get_switch_state 16 */
    SIN(0x3E, 0x58, 0x10, 0x01);
    SIN(0x3E, 0x59, 0x90);                        /* 16 made already: no edge */
    SIN(0x3E, 0x59, 0x7F);                        /* nothing changed */
    SOUT(0x3C, 0x5B, 0x89, 0x0E, 0x14, 0x00, 0x0A);         /* 91: switch 14 fires coil 0x14 */
    SOUT(0x3C, 0x1E, 0x8B, 0x2A, 0xFF, 0x15, 0x16, 0xFF);   /* 30: button 42, its first coil 0x15 */
    SOUT(0x3C, 0x17, 0x85, 0x03, 0x14);           /* 23: coil 3 pulsed */
    SOUT(0x3C, 0x12, 0x85, 0x04, 0x05);           /* 18: coil 4 held on */
    SOUT(0x3C, 0x12, 0x85, 0x04, 0x05);           /* again: held already */
    SOUT(0x3C, 0x16, 0x83, 0x04);                 /* 22: let go */
    SOUT(0x3C, 0x12, 0x85);                       /* 18 split over two writes: held on */
    SOUT(0x04, 0x05);
    ph_spk_out(PB, page, sizeof page);
    SIN(0x3E, 0x59, 0x8E);                        /* 14 made: its rule fires */
    ph_spk_in(PB, row, sizeof row);
    SIN(0x3E, 0x59, 0xAA);                        /* the flipper button made: its coil fires */
    SIN(0x3E, 0x59, 0x0E);                        /* 14 open */
    SOUT(0x3C, 0x5C, 0x83, 0x0E);                 /* 92: 14's rule cleared */
    SIN(0x3E, 0x59, 0x8E);                        /* 14 made: nothing fires */
}

static int mono_handled;
static void mono_handler(int sig, siginfo_t *si, void *uc) { (void)sig; (void)si; (void)uc; mono_handled++; }

/* argv[2] "mono": Mono's own handler in front of ours and back behind it; a fault it returns from is no crash */
static void mono(void)
{
    struct sigaction sa;
    memset(&sa, 0, sizeof sa);
    sa.sa_sigaction = mono_handler; sa.sa_flags = SA_SIGINFO;
    sigaction(SIGSEGV, &sa, NULL);
    sigaction(SIGFPE, &sa, NULL);
    ph_hook();                                    /* what the 2 s thread does */
    siginfo_t si;
    memset(&si, 0, sizeof si);
    si.si_code = SEGV_MAPERR;                     /* a null reference in managed code: Mono throws and returns */
    ph_on_crash(SIGSEGV, &si, NULL);
    si.si_code = FPE_INTDIV;                      /* a division by zero: the same */
    ph_on_crash(SIGFPE, &si, NULL);
    si.si_code = 0; si.si_pid = 4242;             /* sent by another program: a crash whatever Mono does */
    ph_on_crash(SIGSEGV, &si, NULL);
    if (mono_handled != 3) { fprintf(stderr, "mono's handler ran %d times\n", mono_handled); exit(1); }
}

int main(int argc, char **argv)
{
    if (argc > 2 && !strcmp(argv[2], "mono")) ph_handled_ok = 1;
    ph_init(argc > 1 ? argv[1] : ".");
    if (argc > 2 && !strcmp(argv[2], "mono")) {
        mono();
        return 0;
    }
    if (argc > 2 && (!strcmp(argv[2], "warden") || !strcmp(argv[2], "pinotaur"))) {
        if (!strcmp(argv[2], "warden")) warden(); else pinotaur();
        pthread_mutex_lock(&ph_mx);
        ph_write();
        pthread_mutex_unlock(&ph_mx);
        return 0;
    }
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
