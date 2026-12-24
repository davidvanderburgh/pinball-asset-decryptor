/* pbiosw.c - the cabinet buttons of a Pinball Brothers machine (Alien, ABBA,
 * Queen), read off its I/O board for the boot menu (PAD-2374,
 * tools/pbio_emu/MULTIBOOT.md).
 *
 *     pbiosw NAME=SWITCH ... [TTY ...]
 *
 * NAME is what to print (L, R, S); SWITCH its number on the board (0..95).
 * The ttys are the board's (/dev/ttyACM0, /dev/ttyUSB0), as pinprog opens
 * them: commands go to the first one that opens, answers are taken from any.
 * Printed on stdout, one line each, the lines dpselect --input pipe reads:
 *
 *     ready            the board answered; the levels below are from now on
 *     sw NAME 1|0      NAME is pressed / let go: every NAME once after ready,
 *                      then on every change
 *     wait <why>       no board yet (tried again every second, said once)
 *
 * THE PROTOCOL is the one in tools/pbio_emu/pbioboard.py.  This only ever
 * ASKS: "firmware version" (0x00, pinprog's own keepalive) until something
 * answers, then "read switch" (0x53) round and round, one question in flight
 * at a time.  It sets nothing on the board, so the game finds it as it does
 * at any start.  A switch change the board reports by itself (0x31) is taken
 * too.  It runs until the menu closes the pipe or the launcher kills it.
 *
 * One static program: nothing of the machine's libraries is needed.
 */
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <termios.h>
#include <time.h>
#include <unistd.h>

#define MAXSW 8
#define MAXTTY 4

struct sw { char name[8]; int num, level; };
struct tty { const char *path; int fd; unsigned char buf[64]; int n; };

static struct sw sws[MAXSW];
static struct tty ttys[MAXTTY];
static int nsw, ntty;

static long now_ms(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec * 1000L + t.tv_nsec / 1000000L;
}

static void say(const char *line)
{
    size_t n = strlen(line);
    if (write(1, line, n) != (ssize_t)n)
        exit(0);                        /* the menu is gone */
}

static void set_level(struct sw *s, int on)
{
    char line[32];
    if (s->level == on)
        return;
    s->level = on;
    snprintf(line, sizeof line, "sw %s %d\n", s->name, on);
    say(line);
}

static void close_all(void)
{
    for (int i = 0; i < ntty; i++) {
        if (ttys[i].fd >= 0)
            close(ttys[i].fd);
        ttys[i].fd = -1;
        ttys[i].n = 0;
    }
}

static int open_all(void)               /* how many opened */
{
    int got = 0;
    for (int i = 0; i < ntty; i++) {
        struct termios t;
        int fd = open(ttys[i].path, O_RDWR | O_NOCTTY | O_NONBLOCK | O_CLOEXEC);
        ttys[i].fd = fd;
        ttys[i].n = 0;
        if (fd < 0)
            continue;
        got++;
        if (tcgetattr(fd, &t))
            continue;
        cfmakeraw(&t);
        t.c_cflag |= CLOCAL | CREAD;
        t.c_cflag &= ~HUPCL;            /* closing it must not reset the board */
        cfsetispeed(&t, B115200);
        cfsetospeed(&t, B115200);
        tcsetattr(fd, TCSANOW, &t);
        tcflush(fd, TCIOFLUSH);
    }
    return got;
}

static int ask(const unsigned char *f, int n)
{
    for (int i = 0; i < ntty; i++)
        if (ttys[i].fd >= 0)
            return write(ttys[i].fd, f, n) == n ? 0 : -1;
    return -1;
}

/* One board frame: 0x50|len type data.  Returns 1 when it answers a question
 * (everything but a switch change does). */
static int frame(const unsigned char *f, int len, struct sw *asked)
{
    if (len == 4 && f[1] == 0x31) {
        for (int i = 0; i < nsw; i++)
            if (sws[i].num == f[2])
                set_level(&sws[i], f[3] != 0);
        return 0;
    }
    if (len == 3 && asked && f[1] != 0x00 && f[1] != 0x01)
        set_level(asked, f[2] != 0);
    return 1;
}

/* Reads until the answer is here (1), *ms* are over (0) or the port is gone (-1) */
static int answer(struct sw *asked, int ms)
{
    long end = now_ms() + ms;
    for (;;) {
        struct pollfd p[MAXTTY];
        int k = 0, idx[MAXTTY], got = 0;
        long left = end - now_ms();
        if (left <= 0)
            return 0;
        for (int i = 0; i < ntty; i++)
            if (ttys[i].fd >= 0) {
                idx[k] = i;
                p[k].fd = ttys[i].fd;
                p[k].events = POLLIN;
                p[k++].revents = 0;
            }
        if (!k || poll(p, k, (int)left) < 0)
            return -1;
        for (int j = 0; j < k; j++) {
            struct tty *t = &ttys[idx[j]];
            ssize_t r;
            if (!p[j].revents)
                continue;
            r = read(t->fd, t->buf + t->n, sizeof t->buf - t->n);
            if (r <= 0) {
                if (r < 0 && (errno == EAGAIN || errno == EINTR))
                    continue;
                return -1;              /* unplugged, or the board restarts */
            }
            t->n += (int)r;
            for (;;) {
                int len;
                while (t->n && ((t->buf[0] & 0xF0) != 0x50 || (t->buf[0] & 0x0F) < 2))
                    memmove(t->buf, t->buf + 1, --t->n);        /* find the next header */
                if (!t->n || t->n < (len = t->buf[0] & 0x0F))
                    break;
                got |= frame(t->buf, len, asked);
                memmove(t->buf, t->buf + len, t->n -= len);
            }
        }
        if (got)
            return 1;
    }
}

static void nap(int ms)
{
    struct timespec t = { ms / 1000, (ms % 1000) * 1000000L };
    nanosleep(&t, NULL);
}

int main(int argc, char **argv)
{
    static const unsigned char version[2] = { 0xA2, 0x00 };
    const char *said = NULL;

    signal(SIGPIPE, SIG_IGN);
    for (int i = 1; i < argc; i++) {
        char *eq = strchr(argv[i], '='), *end;
        if (argv[i][0] == '/') {
            if (ntty == MAXTTY)
                return 2;
            ttys[ntty].fd = -1;
            ttys[ntty++].path = argv[i];
            continue;
        }
        if (!eq || eq == argv[i] || (size_t)(eq - argv[i]) >= sizeof sws[0].name || nsw == MAXSW) {
            fprintf(stderr, "usage: pbiosw NAME=SWITCH ... [TTY ...]\n");
            return 2;
        }
        if (!eq[1])
            continue;                   /* a title with no such button */
        sws[nsw].num = (int)strtol(eq + 1, &end, 10);
        if (*end || sws[nsw].num < 0 || sws[nsw].num > 95) {
            fprintf(stderr, "pbiosw: %s: a switch is 0..95\n", argv[i]);
            return 2;
        }
        memcpy(sws[nsw].name, argv[i], (size_t)(eq - argv[i]));
        sws[nsw++].level = -1;
    }
    if (!ntty) {
        ttys[0].path = "/dev/ttyACM0";
        ttys[1].path = "/dev/ttyUSB0";
        ttys[0].fd = ttys[1].fd = -1;
        ntty = 2;
    }
    for (;;) {
        const char *why = NULL;
        int silent = 0;
        if (!open_all())
            why = "wait no I/O board\n";
        else if (ask(version, 2) || answer(NULL, 1000) != 1)
            why = "wait the I/O board does not answer\n";
        if (why) {
            if (why != said)
                say(said = why);
            close_all();
            nap(1000);
            continue;
        }
        said = NULL;
        say("ready\n");
        for (int i = 0; i < nsw; i++)
            sws[i].level = -1;
        while (silent < 5) {
            for (int i = 0; i < nsw; i++) {
                unsigned char q[3] = { 0xA3, 0x53, (unsigned char)sws[i].num };
                int r = ask(q, 3) ? -1 : answer(&sws[i], 300);
                silent = r == 1 ? 0 : r ? 5 : silent + 1;
                if (silent >= 5)
                    break;
            }
            nap(15);
        }
        close_all();                    /* the board went quiet: from the start */
    }
}
