/* rwgroup.c - REWIND for a run that is more than one program (PAD-2735).
 *
 *   rwgroup <control file> [--ns PID] [--member PID]... [--clock BLOCK]
 *                          [--leave NAME]... [--wait MS]                 (root)
 *
 * The Stern rigs rewind one process and tell its renderer to follow
 * (spike2_emu/padrewind.c). The other makers' games are two programs talking
 * over a socket, an X server that draws for them, a board simulator on a serial
 * line. Take only the game back and the rest disagrees with it: the X server is
 * thousands of requests ahead, the board remembers a ball the game has not
 * served. So all of them are frozen in the same instant, pictured, and put back
 * together (rwproc.h does each one), and with them what was on its way between:
 *   sockets, pipes, ptys   their unread bytes are kept with the picture; on a
 *                          rewind what is queued now is thrown away and the kept
 *                          bytes are sent again. (The kernel's own TCP sequence
 *                          numbers never go back and need not: both ends only
 *                          see the bytes.)
 *   eventfd, timerfd       count and time left
 *   shared memory          each object once, whoever maps it
 *   the clock              the game's time stood still since the picture: the
 *                          credit goes into padspeed.c's block (replay/)
 * What reaches outside (the sound pipe, the game's files on disk) stays as it is.
 *
 * WHO IS IN IT: with --ns every process of PID's pid namespace (a boxed run,
 * xbox_emu/box.sh), less the shells and sleeps that only started it; with
 * --member those processes.
 *
 * A COPY HOLDS THE GAME'S FILES OPEN. A socket or pipe to another program is
 * shut in the copy at once: its other end has to hear when the game closes it.
 * A picture whose socket has since been closed cannot be gone back to; the next
 * nearest one is taken.
 *
 * --vdso PID: a member that is a static program gets a clock that goes back too.
 *
 * The control file is a small block (struct rwctl) any window of the run maps:
 * it asks by adding one to `req`.
 */
#include "rwproc.h"
#include <arpa/inet.h>
#include <linux/netlink.h>
#include <linux/rtnetlink.h>
#include <linux/sock_diag.h>
#include <linux/unix_diag.h>
#include <netinet/in.h>
#include <poll.h>
#include <sys/ioctl.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/sysmacros.h>
#include <sys/timerfd.h>
#include <termios.h>
#include <linux/sockios.h>
#include "padgl.h"
#include "padsw.h"
#include "s3vid.h"

#ifndef SIOCOUTQNSD
#define SIOCOUTQNSD 0x894B
#endif

#define MAGIC       0x444e5752u     /* "RWND" */
#define MAXM        24
#define MAXSNAP     40
#define SHM_MAX     (64ul << 20)
#define SHM_PICTURE (1ul << 20)     /* as big as this it is a screen          */

struct rwctl {                      /* rwctl.py has the same list            */
    unsigned magic;
    unsigned on;                    /* 1: a press will be answered            */
    unsigned req;                   /* +1 per press                 window    */
    unsigned gen;                   /* +1 when a rewind is done               */
    unsigned none;                  /* +1 when there was nothing to go back to */
    unsigned back_ms;               /* how far the last one went              */
    unsigned avail_ms;              /* how far back one could go now          */
    unsigned busy;
    unsigned snaps;                 /* pictures taken, ever                   */
    unsigned freeze_us;             /* the last one's                         */
    unsigned pid;                   /* this program                           */
    unsigned pad[5];
};

enum { K_SOCK = 1, K_PIPE, K_MASTER, K_SLAVE, K_EVENT, K_TIMER };

/* One kernel object with a state of its own, by one member that holds it. */
struct obj {
    int kind, m, fd;
    ul ino;                         /* socket, pipe; the pty's number         */
    int n; char *data;              /* unread bytes                           */
    int pm, pfd;                    /* who sends them again                   */
    u64 count;
    struct itimerspec left;
};
struct shobj { int m; ul a, len; unsigned maj, min; ul ino, off; char *data; int bad; };

struct member {
    int used; struct proc g; int pidfd;
    struct map *sh; int nsh, known; /* its shared memory, as the last picture found it */
};

static int clock_mine(void);

/* Files that go back with the run (--back): their length, and what is in them
 * when they are small. For what the run's programs write for each other, and
 * for a log somebody follows from outside: to him it simply gets shorter. */
#define MAXFB 8
#define FB_SMALL 65536
static const char *fback[MAXFB]; static int nfback;

struct gsnap {
    double at, idle;                /* at the freeze; held time up to then    */
    unsigned credit;                /* the clock block's, at the freeze       */
    unsigned id; u64 gl_head, gl_frame; char *sw;          /* the partners    */
    int nm, m[MAXM]; struct psnap p[MAXM];
    struct obj *o; int no;
    struct shobj *s; int ns;
    struct { off_t size; char *data; } f[MAXFB];
};

static volatile struct rwctl *ctl;
static volatile unsigned *clk;
static struct member mem[MAXM];
static struct gsnap *ring[MAXSNAP]; static int nring;
static int ns_pid, given[MAXM], ngiven;
static const char *leave[16]; static int nleave;
static const char *ctl_path, *clk_path;
/* Files that stay in the present though a program maps them: what the host's own
 * programs are at the other end of. By inode, since a run binds them to other names. */
static struct { unsigned maj, min; ul ino; } now_s[16]; static int nnow;

/* PARTNERS (Spike 3): the programs that draw the picture and decode the video run
 * outside the run, on the graphics card, and cannot be copied. The renderer keeps a
 * log it can undo to a mark (padgl.h), the video host starts its streams again
 * (s3vid.h: a new session, as after loading a save state), and the window's block
 * (padsw.h) has the presses and the answers, as on Spike 2 (padrewind.c). */
static volatile padgl_hdr *gl;
static volatile struct s3vid_feed *feed;
static volatile struct padsw_shm *sw;
static unsigned next_id = 1; static u64 frame0;
static int diag = -1;
static double step_ms = 2500, back_ms = 10000, held_ms;
static int depth = 24, off, fails;

static struct peer { ul a, b; } *peers; static int npeers;   /* unix sockets  */

/* ---------------------------------------------------------------- who */

static void drop_dead(void);

static int is_helper(const char *c)
{
    static const char *const H[] = { "bash", "sh", "dash", "sleep", "runuser", "su",
        "setsid", "tail", "padsnap", "timeout", "cat", "grep", "nsenter", 0 };
    int i;
    for (i = 0; H[i]; i++) if (!strcmp(c, H[i])) return 1;
    for (i = 0; i < nleave; i++) if (!strcmp(c, leave[i])) return 1;
    return 0;
}

static u64 born_at(int p, char *state)
{
    char b[600], *q; u64 v = 0;
    if (!proc_text(p, "stat", b, sizeof b) || !(q = strrchr(b, ')'))) return 0;
    *state = q[2];
    sscanf(q + 1, " %*c %*d %*d %*d %*d %*d %*u %*u %*u %*u %*u %*u %*u %*d %*d %*d %*d %*d %*d %llu", &v);
    return v;
}

static double up_ticks(void)
{
    struct timespec t;
    clock_gettime(CLOCK_BOOTTIME, &t);
    return ((double)t.tv_sec + t.tv_nsec / 1e9) * (double)sysconf(_SC_CLK_TCK);
}

static void member_drop(int k)
{
    if (!mem[k].used) return;
    if (mem[k].g.memfd >= 0) close(mem[k].g.memfd);
    if (mem[k].pidfd >= 0) close(mem[k].pidfd);
    free(mem[k].sh);
    memset(&mem[k], 0, sizeof mem[k]);
}

static int member_alive(int k)
{
    char st;
    return mem[k].used && born_at(mem[k].g.pid, &st) == mem[k].g.born && st != 'Z';
}

/* Started in the run, or a tool that stepped in from outside (nsenter: a window's
 * open line to the game)?  The one's family goes up to the run's first process,
 * the other's leaves the run. Taken back, such a tool would lose its place in
 * the talk with whoever holds its other end. */
static int from_inside(int p)
{
    int i;
    for (i = 0; i < 64 && p > 1; i++) {
        char f[64], b[512], *q; int fd, n;
        if (p == ns_pid) return 1;
        snprintf(f, sizeof f, "/proc/%d/stat", p);
        if ((fd = open(f, O_RDONLY | O_CLOEXEC)) < 0) return 0;
        n = (int)read(fd, b, sizeof b - 1);
        close(fd);
        if (n <= 0) return 0;
        b[n] = 0;
        if (!(q = strrchr(b, ')')) || sscanf(q + 1, " %*c %d", &p) != 1) return 0;
    }
    return 0;
}

static void member_add(int p, int named)
{
    char st; u64 b = born_at(p, &st); int k, room = -1; char c[17]; int n;
    if (!b || st == 'Z') return;
    for (k = 0; k < MAXM; k++) {
        if (!mem[k].used) { if (room < 0) room = k; continue; }
        if (mem[k].g.pid == p) {
            if (mem[k].g.born == b) return;
            member_drop(k); room = k;
        }
    }
    n = proc_text(p, "comm", c, sizeof c);
    while (n > 0 && c[n - 1] == '\n') c[--n] = 0;
    if (!named && is_helper(c)) return;
    /* A tool that only looks in (a picture taken, a switch pressed) is gone
     * again in a moment: leave it be. */
    if (!named && up_ticks() - (double)b < 4.0 * (double)sysconf(_SC_CLK_TCK)) return;
    if (room < 0 || (!named && !from_inside(p))) return;
    if (proc_open(&mem[room].g, p)) return;
    mem[room].g.again = 1;
    mem[room].pidfd = (int)syscall(SYS_pidfd_open, p, 0);
    mem[room].used = 1;
    say("%s (%d)", mem[room].g.comm, p);
}

/* The run's programs as they are now. */
static int members(void)
{
    int k, n = 0;
    drop_dead();                    /* before one of their places is taken    */
    for (k = 0; k < MAXM; k++) if (mem[k].used && !member_alive(k)) member_drop(k);
    for (k = 0; k < ngiven; k++) member_add(given[k], 1);
    if (ns_pid) {
        DIR *d = opendir("/proc"); struct dirent *e; char mine[64], l[64], f[64]; ssize_t q;
        snprintf(f, sizeof f, "/proc/%d/ns/pid", ns_pid);
        q = readlink(f, mine, sizeof mine - 1);
        if (q < 0) { if (d) closedir(d); return 0; }
        mine[q] = 0;
        while (d && (e = readdir(d))) {
            int p = atoi(e->d_name);
            if (!p) continue;
            snprintf(f, sizeof f, "/proc/%d/ns/pid", p);
            q = readlink(f, l, sizeof l - 1);
            if (q < 0) continue;
            l[q] = 0;
            if (!strcmp(l, mine)) member_add(p, 0);
        }
        if (d) closedir(d);
    }
    for (k = 0; k < MAXM; k++) n += mem[k].used;
    return n;
}

/* Is the run held (the app's Pause is SIGSTOP)? */
static int is_held(void)
{
    int k; char st;
    for (k = 0; k < MAXM; k++)
        if (mem[k].used && born_at(mem[k].g.pid, &st) && (st == 'T' || st == 't')) return 1;
    return 0;
}

/* Does one of them wait for a command it has just started (Scooby-Doo's `md5sum` and
 * `sync` while it loads)? Such a command is not in the picture: back there, the
 * program would wait for one that is long gone. An old one it keeps is no matter. */
static int has_errand(void)
{
    int k, j, found = 0;
    for (k = 0; k < MAXM && !found; k++) {
        char f[64]; DIR *d; struct dirent *e;
        if (!mem[k].used) continue;
        snprintf(f, sizeof f, "/proc/%d/task", mem[k].g.pid);
        if (!(d = opendir(f))) continue;
        while (!found && (e = readdir(d))) {
            char b[4096], *q = b, c[17], st; int at, n, t = atoi(e->d_name);
            if (!t) continue;
            snprintf(f, sizeof f, "/proc/%d/task/%d/children", mem[k].g.pid, t);
            if ((at = open(f, O_RDONLY | O_CLOEXEC)) < 0) continue;
            n = (int)read(at, b, sizeof b - 1);
            close(at);
            b[n > 0 ? n : 0] = 0;
            while (!found && *q) {
                int p = (int)strtol(q, &q, 10); u64 born;
                while (*q == ' ') q++;
                if (!p) break;
                for (j = 0; j < MAXM; j++) if (mem[j].used && mem[j].g.pid == p) break;
                if (j < MAXM || !(born = born_at(p, &st))) continue;
                if (proc_text(p, "comm", c, sizeof c) > 0 && !strncmp(c, "padsnap", 7)) continue;
                found = up_ticks() - (double)born < 30.0 * (double)sysconf(_SC_CLK_TCK);
            }
        }
        closedir(d);
    }
    return found;
}

static void let_all_go(void)
{ int k; for (k = 0; k < MAXM; k++) if (mem[k].used && mem[k].g.nl) let_go(&mem[k].g); }

/* All of them in one go: everybody is told to stop before anybody is waited for. */
static int stop_group(void)
{
    int k, more = 1;
    for (k = 0; k < MAXM; k++) mem[k].g.nl = 0;
    while (more) {
        more = 0;
        for (k = 0; k < MAXM; k++) {
            int r;
            if (!mem[k].used) continue;
            r = stop_ask(&mem[k].g);
            if (r < 0) goto bad;
            more += r;
        }
        for (k = 0; k < MAXM; k++) if (mem[k].used && stop_wait(&mem[k].g)) goto bad;
    }
    for (k = 0; k < MAXM; k++) if (mem[k].used && !has_leader(&mem[k].g)) goto bad;
    return 0;
bad:
    let_all_go();
    return -1;
}

/* ---------------------------------------------------------------- between them */

static int take_fd(int m, int fd)
{ return (int)syscall(SYS_pidfd_getfd, mem[m].pidfd, fd, 0); }

/* Another opening of the same pipe or line, which never blocks. */
static int reopen(int m, int fd, int how)
{
    char p[64];
    snprintf(p, sizeof p, "/proc/%d/fd/%d", mem[m].g.pid, fd);
    return open(p, how | O_NONBLOCK | O_NOCTTY | O_CLOEXEC);
}

/* Which unix socket is whose other end: asked of the kernel, in the run's own
 * network namespace. */
static void peers_read(void)
{
    struct { struct nlmsghdr h; struct unix_diag_req r; } q;
    static char b[65536] __attribute__((aligned(8)));
    static int room;
    if (diag < 0) return;
    npeers = 0;
    memset(&q, 0, sizeof q);
    q.h.nlmsg_len = sizeof q; q.h.nlmsg_type = SOCK_DIAG_BY_FAMILY;
    q.h.nlmsg_flags = NLM_F_REQUEST | NLM_F_DUMP;
    q.r.sdiag_family = AF_UNIX; q.r.udiag_states = ~0u; q.r.udiag_show = UDIAG_SHOW_PEER;
    if (send(diag, &q, sizeof q, 0) < 0) return;
    for (;;) {
        ssize_t n = recv(diag, b, sizeof b, 0); struct nlmsghdr *h = (void *)b;
        if (n <= 0) return;
        for (; NLMSG_OK(h, n); h = NLMSG_NEXT(h, n)) {
            struct unix_diag_msg *u = NLMSG_DATA(h); struct rtattr *a; int l;
            if (h->nlmsg_type == NLMSG_DONE || h->nlmsg_type == NLMSG_ERROR) return;
            l = (int)(h->nlmsg_len - NLMSG_LENGTH(sizeof *u));
            for (a = (void *)(u + 1); RTA_OK(a, l); a = RTA_NEXT(a, l))
                if (a->rta_type == UNIX_DIAG_PEER) {
                    if (npeers == room) {
                        struct peer *x = realloc(peers, sizeof *peers * (size_t)(room = room * 2 + 256));
                        if (!x) return;
                        peers = x;
                    }
                    peers[npeers].a = u->udiag_ino;
                    peers[npeers++].b = *(unsigned *)RTA_DATA(a);
                }
        }
    }
}
static ul peer_of(ul ino)
{
    int i;
    for (i = 0; i < npeers; i++) if (peers[i].a == ino) return peers[i].b;
    return 0;
}

static void diag_open(void)
{
    char f[64]; int k, mine, his;
    if (diag >= 0) return;
    for (k = 0; k < MAXM && !mem[k].used; k++) ;
    if (k == MAXM) return;
    snprintf(f, sizeof f, "/proc/%d/ns/net", mem[k].g.pid);
    mine = open("/proc/self/ns/net", O_RDONLY | O_CLOEXEC);
    his = open(f, O_RDONLY | O_CLOEXEC);
    if (mine >= 0 && his >= 0 && !setns(his, CLONE_NEWNET)) {
        diag = socket(AF_NETLINK, SOCK_RAW | SOCK_CLOEXEC, NETLINK_SOCK_DIAG);
        if (setns(mine, CLONE_NEWNET)) say("could not come back from the run's network");
    }
    if (mine >= 0) close(mine);
    if (his >= 0) close(his);
}

/* The member and file that hold the other end of this socket. */
static int find_peer(struct gsnap *s, struct obj *o, int fd)
{
    struct sockaddr_storage me, he, x; socklen_t l = sizeof me; ul ino = 0; int i;
    memset(&me, 0, sizeof me);
    if (getsockname(fd, (void *)&me, &l)) return -1;
    if (me.ss_family == AF_UNIX) {
        ino = peer_of(o->ino);
        if (!ino) { peers_read(); ino = peer_of(o->ino); }
        if (!ino) return -1;
    } else {
        l = sizeof he; memset(&he, 0, sizeof he);
        if (getpeername(fd, (void *)&he, &l)) return -1;
    }
    for (i = 0; i < s->no; i++) {
        struct obj *p = &s->o[i]; int q, same;
        if (p->kind != K_SOCK || p == o) continue;
        if (ino) { if (p->ino == ino) { o->pm = p->m; o->pfd = p->fd; return 0; } continue; }
        q = take_fd(p->m, p->fd);
        if (q < 0) continue;
        memset(&x, 0, sizeof x); l = sizeof x;
        same = !getsockname(q, (void *)&x, &l) && x.ss_family == he.ss_family
            && ((struct sockaddr_in *)&x)->sin_port == ((struct sockaddr_in *)&he)->sin_port;
        if (same) {
            memset(&x, 0, sizeof x); l = sizeof x;
            same = !getpeername(q, (void *)&x, &l)
                && ((struct sockaddr_in *)&x)->sin_port == ((struct sockaddr_in *)&me)->sin_port;
        }
        close(q);
        if (same) { o->pm = p->m; o->pfd = p->fd; return 0; }
    }
    return -1;
}

/* A line in a plain mode gives back what is put in. */
static int is_plain(int fd)
{
    struct termios t;
    return !tcgetattr(fd, &t) && !(t.c_lflag & (ICANON | ECHO)) && !(t.c_oflag & OPOST);
}

/* Read what is waiting in a pipe or a line, all of it. */
static int drain(int fd, char **to)
{
    static char b[1 << 20]; int n = 0; ssize_t r; struct pollfd p = { fd, POLLIN, 0 };
    while (n < (int)sizeof b && poll(&p, 1, 0) > 0 && (p.revents & POLLIN)) {
        int have = 0;
        if (ioctl(fd, FIONREAD, &have) || have <= 0) break;
        if (have > (int)sizeof b - n) have = (int)sizeof b - n;
        r = read(fd, b + n, (size_t)have);
        if (r <= 0) break;
        n += (int)r;
    }
    if (to && n) { *to = malloc((size_t)n); if (*to) memcpy(*to, b, (size_t)n); }
    return n;
}
static int put(int fd, const char *b, int n)
{
    while (n > 0) {
        ssize_t r = write(fd, b, (size_t)n);
        if (r < 0 && errno == EINTR) continue;
        if (r <= 0) return -1;
        b += r; n -= (int)r;
    }
    return 0;
}

static struct obj *obj_of(struct gsnap *s, int kind, ul ino)
{
    int i;
    for (i = 0; i < s->no; i++)
        if (s->o[i].kind == kind && s->o[i].ino == ino) return &s->o[i];
    return 0;
}

static ul bracket(const char *l)
{ const char *q = strchr(l, '['); return q ? strtoul(q + 1, 0, 10) : 0; }

/* Every socket, pipe, line and counter of the frozen run. */
static void objects(struct gsnap *s)
{
    int k, i;
    for (k = 0; k < s->nm; k++) for (i = 0; i < s->p[k].nf; i++) {
        struct fdrec *f = &s->p[k].f[i]; struct obj o; int fd;
        memset(&o, 0, sizeof o);
        o.m = s->m[k]; o.fd = f->fd; o.pm = -1;
        if (!strncmp(f->link, "socket:[", 8)) { o.kind = K_SOCK; o.ino = bracket(f->link); }
        else if (!strncmp(f->link, "pipe:[", 6)) { o.kind = K_PIPE; o.ino = bracket(f->link); }
        else if (!strcmp(f->link, "anon_inode:[eventfd]")) o.kind = K_EVENT;
        else if (!strcmp(f->link, "anon_inode:[timerfd]")) o.kind = K_TIMER;
        else if (strstr(f->link, "/ptmx")) {
            unsigned n = 0;
            o.kind = K_MASTER;
            fd = take_fd(o.m, o.fd);
            if (fd < 0) continue;
            ioctl(fd, TIOCGPTN, &n); close(fd);
            o.ino = n;
        } else if (!strncmp(f->link, "/dev/pts/", 9)) {
            o.kind = K_SLAVE; o.ino = strtoul(f->link + 9, 0, 10);
        } else continue;
        if (o.kind < K_EVENT && obj_of(s, o.kind, o.ino)) continue;
        if ((s->no & 63) == 0) {
            struct obj *x = realloc(s->o, sizeof o * (size_t)(s->no + 64));
            if (!x) return;
            s->o = x;
        }
        s->o[s->no++] = o;
    }
}

/* Keep what is under way. 0, or 1: not a moment to come back to. */
static int objects_keep(struct gsnap *s)
{
    static char b[4 << 20];
    int i;
    for (i = 0; i < s->no; i++) {
        struct obj *o = &s->o[i]; int fd, n = 0;
        if (o->kind == K_EVENT || o->kind == K_TIMER) {
            char p[64], t[1024], *q;
            snprintf(p, sizeof p, "fdinfo/%d", o->fd);
            proc_text(mem[o->m].g.pid, p, t, sizeof t);
            if (o->kind == K_EVENT) {
                if ((q = strstr(t, "eventfd-count:"))) o->count = strtoull(q + 14, 0, 16);
            } else {
                fd = take_fd(o->m, o->fd);
                if (fd >= 0) { timerfd_gettime(fd, &o->left); close(fd); }
            }
            continue;
        }
        fd = o->kind == K_PIPE ? reopen(o->m, o->fd, O_RDWR)
           : o->kind == K_SLAVE ? reopen(o->m, o->fd, O_RDWR) : take_fd(o->m, o->fd);
        if (fd < 0) continue;
        if (o->kind == K_SOCK) {
            int out = 0, ty = 0; socklen_t l = sizeof ty; ssize_t r;
            getsockopt(fd, SOL_SOCKET, SO_TYPE, &ty, &l);
            if (!ioctl(fd, SIOCOUTQNSD, &out) && out > 0) { close(fd); return 1; }
            if (ioctl(fd, FIONREAD, &n) || n <= 0) { close(fd); continue; }
            if (find_peer(s, o, fd)) { close(fd); continue; }   /* from outside: not ours */
            if (ty != SOCK_STREAM || n > (int)sizeof b) { close(fd); return 1; }
            r = recv(fd, b, sizeof b, MSG_PEEK | MSG_DONTWAIT);
            close(fd);
            if (r < n) return 1;
            n = (int)r;
            o->data = malloc((size_t)n);
            if (!o->data) return 1;
            memcpy(o->data, b, (size_t)n); o->n = n;
            continue;
        }
        if (ioctl(fd, FIONREAD, &n) || n <= 0) { close(fd); continue; }
        if (o->kind == K_PIPE) {
            o->n = drain(fd, &o->data);
            n = put(fd, o->data, o->n);
            close(fd);
            if (n) { say("a pipe did not take its bytes back"); return 1; }
            continue;
        }
        {   /* a serial line: read, and say it again from the other side */
            struct obj *p = obj_of(s, o->kind == K_MASTER ? K_SLAVE : K_MASTER, o->ino); int q;
            if (!p) { close(fd); continue; }
            q = p->kind == K_MASTER ? take_fd(p->m, p->fd) : reopen(p->m, p->fd, O_RDWR);
            if (q < 0 || !is_plain(o->kind == K_MASTER ? q : fd)) {
                if (q >= 0) close(q);
                close(fd);
                return 1;
            }
            o->n = drain(fd, &o->data); o->pm = p->m; o->pfd = p->fd;
            n = put(q, o->data, o->n);
            close(q); close(fd);
            if (n) { say("a serial line did not take its bytes back"); return 1; }
        }
    }
    return 0;
}

static int objects_back(struct gsnap *s)
{
    static char b[1 << 20];
    int i, pass, bad = 0;
    /* Twice: what a full socket still held back comes once there is room. */
    for (pass = 0; pass < 2; pass++) for (i = 0; i < s->no; i++) {
        struct obj *o = &s->o[i]; int fd;
        if (o->kind == K_EVENT || o->kind == K_TIMER) continue;
        fd = o->kind == K_PIPE || o->kind == K_SLAVE ? reopen(o->m, o->fd, O_RDWR)
                                                     : take_fd(o->m, o->fd);
        if (fd < 0) continue;
        if (o->kind == K_SOCK) {
            int guard = 0; int n = 0;
            if (!ioctl(fd, FIONREAD, &n) && n > 0) {
                struct obj t = *o;
                if (!find_peer(s, &t, fd))
                    while (recv(fd, b, sizeof b, MSG_DONTWAIT) > 0 && ++guard < 64) ;
            }
        } else {
            struct obj *p = o->kind == K_PIPE ? o
                : obj_of(s, o->kind == K_MASTER ? K_SLAVE : K_MASTER, o->ino);
            if (p) drain(fd, 0);
        }
        close(fd);
    }
    for (i = 0; i < s->no; i++) {
        struct obj *o = &s->o[i]; int fd, r;
        if (o->kind == K_EVENT || o->kind == K_TIMER) {
            fd = take_fd(o->m, o->fd);
            if (fd < 0) continue;
            if (o->kind == K_TIMER) timerfd_settime(fd, 0, &o->left, 0);
            else {
                struct pollfd p = { fd, POLLIN, 0 }; u64 v; int guard = 0;
                while (poll(&p, 1, 0) > 0 && (p.revents & POLLIN) && ++guard < 100000)
                    if (read(fd, &v, 8) != 8) break;
                if (o->count && write(fd, &o->count, 8) != 8) bad++;
            }
            close(fd);
            continue;
        }
        if (!o->n) continue;
        if (o->kind == K_SOCK) {
            int n = 0;
            fd = take_fd(o->pm, o->pfd);
            while (fd >= 0 && n < o->n) {
                ssize_t k = send(fd, o->data + n, (size_t)(o->n - n), MSG_DONTWAIT | MSG_NOSIGNAL);
                if (k <= 0) break;
                n += (int)k;
            }
            r = n < o->n;
        } else {
            fd = o->kind == K_PIPE ? reopen(o->m, o->fd, O_RDWR)
               : o->kind == K_SLAVE ? take_fd(o->pm, o->pfd) : reopen(o->pm, o->pfd, O_RDWR);
            r = fd < 0 || put(fd, o->data, o->n);
        }
        if (fd >= 0) close(fd);
        if (r) { bad++; say("%d bytes between the programs did not go back", o->n); }
    }
    return bad;
}

/* ---------------------------------------------------------------- shared memory */

static int shared_state(const struct map *m)
{
    const char *b;
    if (m->pr[3] != 's' || m->pr[1] != 'w' || kernel_map(m)) return 0;
    if (!strncmp(m->name, "/dev/", 5) && strncmp(m->name, "/dev/shm/", 9)
        && strncmp(m->name, "/dev/zero", 9)) return 0;
    { int i; for (i = 0; i < nnow; i++)
        if (m->ino == now_s[i].ino && m->maj == now_s[i].maj && m->min == now_s[i].min) return 0; }
    b = strrchr(m->name, '/');
    if (b && ctl_path && !strcmp(b, strrchr(ctl_path, '/') ? strrchr(ctl_path, '/') : ctl_path)) return 0;
    if (b && clk_path && !strcmp(b, strrchr(clk_path, '/') ? strrchr(clk_path, '/') : clk_path)) return 0;
    return m->b - m->a <= SHM_MAX;
}

/* The list is the last picture's, so that nobody waits while it is read; the
 * copy's own says afterwards whether it was still right (shared_list again). */
static int shared_list(struct member *q, const struct map *m, int n)
{
    int i, k = 0, same = q->known;
    for (i = 0; i < n; i++) if (shared_state(&m[i])) {
        if (k < q->nsh && q->sh[k].a == m[i].a && q->sh[k].b == m[i].b && q->sh[k].ino == m[i].ino) { k++; continue; }
        same = 0;
        if (k >= q->nsh) {
            struct map *x = realloc(q->sh, sizeof *x * (size_t)(q->nsh + 16));
            if (!x) return 0;
            q->sh = x; q->nsh += 16;
            memset(x + k, 0, sizeof *x * 16);
        }
        q->sh[k++] = m[i];
    }
    if (k < q->nsh && q->sh[k].a) same = 0;
    for (i = k; i < q->nsh; i++) memset(&q->sh[i], 0, sizeof q->sh[i]);
    q->known = 1;
    return same;
}

static void *room_for(size_t n)
{
    void *p = mmap(0, n, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    return p == MAP_FAILED ? 0 : p;
}

static int shared_keep(struct gsnap *s)
{
    int k, i, j;
    for (k = 0; k < s->nm; k++) {
        struct member *q = &mem[s->m[k]]; struct proc *g = &q->g;
        if (!q->known) {
            int n; struct map *m = read_maps(g->pid, &n);
            if (!m) return -1;
            shared_list(q, m, n);
            free(m);
        }
        for (i = 0; i < q->nsh && q->sh[i].a; i++) {
            struct shobj *o; const struct map *m = &q->sh[i]; int have = 0;
            for (j = 0; j < s->ns && !have; j++)
                have = s->s[j].ino == m->ino && s->s[j].maj == m->maj && s->s[j].min == m->min
                    && s->s[j].off <= m->off && s->s[j].off + s->s[j].len >= m->off + (m->b - m->a);
            if (have) continue;
            if ((s->ns & 31) == 0) {
                struct shobj *x = realloc(s->s, sizeof *x * (size_t)(s->ns + 32));
                if (!x) return -1;
                s->s = x;
            }
            o = &s->s[s->ns];
            o->m = s->m[k]; o->a = m->a; o->len = m->b - m->a; o->off = m->off;
            o->ino = m->ino; o->maj = m->maj; o->min = m->min; o->bad = 0;
            o->data = room_for(o->len);
            if (!o->data) return -1;
            /* A screen is copied once the run plays on (shared_rest): it need
             * not be of this very moment, the next frame draws it over. */
            if (o->len >= SHM_PICTURE) { s->ns++; continue; }
            /* A file cut shorter than its mapping cannot be read to the end. */
            if (!game_reads(g, o->a, o->data, o->len)) { munmap(o->data, o->len); continue; }
            s->ns++;
        }
    }
    return 0;
}

/* The black parts of a screen take no room. */
static void shared_rest(struct gsnap *s)
{
    static char b[1 << 18]; int i;
    for (i = 0; i < s->ns; i++) {
        struct shobj *o = &s->s[i]; ul at, k;
        if (o->len < SHM_PICTURE) continue;
        for (at = 0; at < o->len; at += sizeof b) {
            ul n = o->len - at < sizeof b ? o->len - at : sizeof b;
            if (!game_reads(&mem[o->m].g, o->a + at, b, n)) { o->bad = 1; break; }
            for (k = 0; k < n; k += PAGE)
                if (b[k] || memcmp(b + k, b + k + 1, PAGE - 1)) memcpy(o->data + at + k, b + k, PAGE);
        }
    }
}

/* ---------------------------------------------------------------- partners */

static int stays_now(const char *p)
{
    struct stat st;
    if (stat(p, &st)) return -1;
    if (nnow == 16) return -1;
    now_s[nnow].maj = major(st.st_dev); now_s[nnow].min = minor(st.st_dev); now_s[nnow++].ino = st.st_ino;
    return 0;
}

/* Everybody stopped, and nobody half way through telling the renderer something.
 * 1: not this time, nothing is wrong. */
static int stop_quiet(void)
{
    int tries;
    if (!gl) return stop_group();
    if (gl->rw_mark_ack != gl->rw_mark) return 1;           /* the renderer is behind */
    for (tries = 0; tries < 6; tries++) {
        double end = now() + 40; u64 f = gl->frame_seq;
        while (gl->frame_seq == f && now() < end) nap(0.1);
        if (stop_group()) return -1;
        if (!gl->emit_busy) return 0;
        let_all_go();
    }
    return 1;
}

static void followed_keep(struct gsnap *s)
{
    int i, fd; struct stat st;
    for (i = 0; i < nfback; i++) {
        s->f[i].size = -1;
        if ((fd = open(fback[i], O_RDONLY | O_CLOEXEC)) < 0) continue;
        if (!fstat(fd, &st) && S_ISREG(st.st_mode)) {
            s->f[i].size = st.st_size;
            if (st.st_size && st.st_size <= FB_SMALL && (s->f[i].data = malloc((size_t)st.st_size))
                && pread(fd, s->f[i].data, (size_t)st.st_size, 0) != st.st_size) { free(s->f[i].data); s->f[i].data = 0; }
        }
        close(fd);
    }
}
static void followed_back(struct gsnap *s)
{
    int i, fd; struct stat st;
    for (i = 0; i < nfback; i++) {
        if (s->f[i].size < 0 || (fd = open(fback[i], O_WRONLY | O_CLOEXEC)) < 0) continue;
        if (s->f[i].data && pwrite(fd, s->f[i].data, (size_t)s->f[i].size, 0) != s->f[i].size) say("%s did not come back", fback[i]);
        if (!fstat(fd, &st) && st.st_size > s->f[i].size && ftruncate(fd, s->f[i].size)) say("%s did not get shorter", fback[i]);
        close(fd);
    }
}

static int partners_keep(struct gsnap *s)
{
    s->id = next_id++;
    followed_keep(s);
    if (sw) {
        if (!(s->sw = malloc(sizeof(struct padsw_shm)))) return -1;
        memcpy(s->sw, (const void *)sw, sizeof(struct padsw_shm));
        sw->rw_snap = s->id;
    }
    if (gl) {
        s->gl_head = gl->head; s->gl_frame = gl->frame_seq;
        gl->rw_mark_pos = s->gl_head;
        __sync_synchronize();
        gl->rw_mark = s->id;
    }
    return 0;
}

static void partners_back(struct gsnap *s)
{
    int i;
    followed_back(s);
    if (sw) {                                               /* padrewind.c switches_back */
        const struct padsw_shm *o = (const struct padsw_shm *)s->sw;
        memcpy((void *)sw->scr_held, o->scr_held, sizeof o->scr_held);
        memcpy((void *)sw->mrg, o->mrg, sizeof o->mrg);
        sw->mrg_gen = o->mrg_gen;
        sw->tap_gen = o->tap_gen; sw->tap_id = o->tap_id; sw->tap_reads = o->tap_reads;
        sw->scr_src = 'u';
        __sync_synchronize();
        sw->scr_gen++;
    }
    if (feed) {                                             /* s3vidhost.py new_session */
        unsigned n = (unsigned)(now() * 1000) | 1;
        for (i = 0; i < S3VID_CHANNELS; i++) feed->ch[i].closed = 1;
        __sync_synchronize();
        feed->session = n == feed->session ? n + 2 : n;
    }
    if (gl) {
        double end; unsigned u;
        gl->rw_undo_mark = s->id; gl->rw_undo_head = s->gl_head; gl->rw_undo_frame = s->gl_frame;
        __sync_synchronize();
        u = ++gl->rw_undo;
        end = now() + 2500;
        while (gl->rw_undo_ack != u && now() < end) nap(0.3);
        if (gl->rw_undo_ack != u) say("the renderer did not answer - the picture may be off");
        else if (!gl->rw_undo_ok) say("the renderer had no mark %u - the picture may be off", s->id);
        gl->head = s->gl_head; gl->frame_seq = s->gl_frame; gl->emit_busy = 0;
    }
}

/* What the window is told, in its own block and in the control file. */
static unsigned asked(void) { return ctl->req + (sw ? sw->rw_key + sw->rw_req : 0); }
static void tell_busy(unsigned b) { ctl->busy = b; if (sw) sw->rw_busy = b; }
static void tell_none(void) { ctl->none++; if (sw) sw->rw_none++; }
static void tell_avail(unsigned on, unsigned ms)
{ ctl->avail_ms = ms; ctl->on = on; if (sw) { sw->rw_avail_ms = ms; sw->rw_on = on; } }

/* ---------------------------------------------------------------- pictures */

static void free_snap(struct gsnap *s)
{
    int i;
    if (!s) return;
    for (i = 0; i < s->nm; i++)
        psnap_free(mem[s->m[i]].used ? &mem[s->m[i]].g : 0, &s->p[i]);
    for (i = 0; i < s->no; i++) free(s->o[i].data);
    for (i = 0; i < s->ns; i++) munmap(s->s[i].data, s->s[i].len);
    for (i = 0; i < nfback; i++) free(s->f[i].data);
    free(s->o); free(s->s); free(s->sw); free(s);
}
static void drop_at(int k)
{
    free_snap(ring[k]);
    memmove(ring + k, ring + k + 1, sizeof ring[0] * (size_t)(--nring - k));
    if (gl) gl->rw_oldest = nring ? ring[0]->id : next_id;
}
static void drop_all(void) { while (nring) drop_at(nring - 1); }

/* The pictures of a program that has ended are of no use to anybody. */
static void drop_dead(void)
{
    int k, i;
    for (k = nring - 1; k >= 0; k--)
        for (i = 0; i < ring[k]->nm; i++)
            if (!member_alive(ring[k]->m[i])) { drop_at(k); break; }
}

/* Shut, in the copy, what another program is at the other end of. */
static void copy_lets_go(struct gsnap *s, int k)
{
    struct psnap *p = &s->p[k]; struct proc *g = &mem[s->m[k]].g; int i, j, q;
    for (i = 0; i < p->nf; i++) {
        const char *l = p->f[i].link; int shut = 0;
        if (!strncmp(l, "pipe:[", 6)) {
            for (q = 0; q < s->nm && !shut; q++)
                for (j = 0; q != k && j < s->p[q].nf && !shut; j++)
                    shut = !strcmp(s->p[q].f[j].link, l);
        } else if (!strncmp(l, "socket:[", 8)) {
            ul o = peer_of(bracket(l)); char want[64];
            shut = 1;
            if (o) {
                snprintf(want, sizeof want, "socket:[%lu]", o);
                for (j = 0; j < p->nf && shut; j++) shut = strcmp(p->f[j].link, want) != 0;
            }
        } else if (strstr(l, "/ptmx") || !strncmp(l, "/dev/pts/", 9)) shut = 1;
        if (shut) inject(g, p->child, SYS_close, p->f[i].fd, 0, 0, 0, 0, 0, 0);
    }
}

/* Where the freeze goes (PAD_REWIND_TIMES=1). */
static double part[8]; static int parts;
static void lap(int i) { static double l; double t = now(); if (i) part[i] += t - l; l = t; }

static int take_snapshot(void)
{
    struct gsnap *s; double t0 = 0, t1; int i, k, tries, r = 1, same = 1;
    static int told;
    if (!members()) return 1;
    for (i = 0; i < MAXM && !num_pid; i++) if (mem[i].used) number_helper(mem[i].g.pid);
    diag_open();
    for (tries = 0; tries < 8 && r == 1; tries++) {
        s = calloc(1, sizeof *s);
        if (!s) return -1;
        if (tries) nap(3 + tries * 2);
        t0 = now(); lap(0);
        if ((i = stop_quiet())) { free_snap(s); return i; }
        if (gl) t0 = now();                 /* the wait for a frame is not a freeze */
        s->at = now(); s->idle = held_ms; s->credit = clk ? clk[3] : 0;
        lap(1);
        if (has_errand()) { r = 2; goto next; }
        if ((r = clock_mine())) goto next;
        for (k = 0; k < MAXM; k++) if (mem[k].used) {
            s->m[s->nm++] = k;
            if (psnap_read(&mem[k].g, &s->p[s->nm - 1], 1)) { r = -1; goto next; }
        }
        lap(2);
        objects(s);
        r = objects_keep(s);
        lap(3);
        if (r) goto next;
        if (shared_keep(s)) { r = -1; goto next; }
        lap(4);
        for (i = 0; i < s->nm; i++)
            if (psnap_fork(&mem[s->m[i]].g, &s->p[i])) { r = -1; goto next; }
        r = 0;
        if (partners_keep(s)) r = -1;
        lap(5);
next:
        if (r) { for (k = 0; k < MAXM; k++) if (mem[k].used) waits_again(&mem[k].g); }
        t1 = now();
        lap(0);
        let_all_go();
        lap(6);
        if (r) free_snap(s);
    }
    if (r) {
        if (r == 1 && !told++) say("the run is never quiet for a moment");
        return r == 2 ? 1 : r;
    }
    shared_rest(s);
    peers_read();
    for (i = 0; i < s->nm; i++) {
        if (psnap_settle(&mem[s->m[i]].g, &s->p[i])) { free_snap(s); return -1; }
        copy_lets_go(s, i);
        same &= shared_list(&mem[s->m[i]], s->p[i].m, s->p[i].nm);
    }
    if (!same) { free_snap(s); return 1; }  /* a program mapped something new: once more */
    if (nring == MAXSNAP) drop_at(0);
    ring[nring++] = s;
    while (nring > depth) drop_at(0);
    if (getenv("PAD_REWIND_TIMES")) {
        parts++;
        say("stop %.1f  threads+files %.1f  between %.1f  shared %.1f  copies %.1f  let go %.1f  (ms, mean of %d)",
            part[1] / parts, part[2] / parts, part[3] / parts, part[4] / parts, part[5] / parts, part[6] / parts, parts);
    }
    ctl->snaps++; ctl->freeze_us = (unsigned)((t1 - t0) * 1000);
    {
        static double sum, worst; static int n, tr;
        double f = t1 - t0;
        sum += f; n++; tr += tries; if (f > worst) worst = f;
        if (n == 1 || n == 24) {
            int th = 0, mp = 0; ul sh = 0, by = 0;
            for (i = 0; i < s->nm; i++) { th += s->p[i].nt; mp += s->p[i].nm; }
            for (i = 0; i < s->ns; i++) sh += s->s[i].len;
            for (i = 0; i < s->no; i++) by += (ul)s->o[i].n;
            say("%d picture%s, frozen %.1f ms each, %.1f at worst, %d tries (%d programs, %d threads, "
                "%d maps, %lu KB shared, %d sockets and lines with %lu bytes), %ld MB free",
                n, n == 1 ? "" : "s", sum / n, worst, tr, s->nm, th, mp, sh >> 10, s->no, by, mem_avail_mb());
        }
        if (n == 24) { n = tr = 0; sum = worst = 0; }
    }
    return 0;
}

/* ---------------------------------------------------------------- rewind */

/* Can the frozen run go back to this one? */
static int can_go(struct gsnap *s, char *why, size_t n)
{
    int k, i;
    /* Everybody goes back or nobody: a picture from before a program joined would
     * leave it ahead of the others. */
    for (i = 0; i < MAXM; i++) if (mem[i].used) {
        for (k = 0; k < s->nm && s->m[k] != i; k++) ;
        if (k == s->nm) { snprintf(why, n, "%s was not in it yet", mem[i].g.comm); return 0; }
    }
    for (k = 0; k < s->nm; k++) {
        struct proc *g = &mem[s->m[k]].g; struct psnap *p = &s->p[k]; char l[256], c[256];
        if (!mem[s->m[k]].used) { snprintf(why, n, "a program has ended"); return 0; }
        if (maps_back(g, p, 1, 0, 0) < 0) {
            snprintf(why, n, "%s let go of memory only it can map", g->comm); return 0;
        }
        for (i = 0; i < p->nf; i++) {
            const char *w = p->f[i].link;
            if (!w[0]) continue;
            fd_link(g->pid, p->f[i].fd, l, sizeof l);
            if (!strcmp(l, w)) continue;
            fd_link(p->child, p->f[i].fd, c, sizeof c);
            if (strcmp(c, w) && !can_reopen(g, w)) { snprintf(why, n, "%s closed %s", g->comm, w); return 0; }
        }
    }
    return 1;
}

/* ------------------------------------------------------------ --vdso PID */

/* The clock of a static program. padspeed.c cannot be loaded into one (the Spike 1 game runs in a static
 * qemu-arm), and such a game sees the undone seconds as seconds in which nothing reached it: Primus says
 * PINBALL MISSING. So the three clock calls in its copy of the vDSO jump to a page of ours that asks the
 * kernel and takes the undone time off. The page is ordinary memory: it goes back with the run, and criu saves
 * it. The jumps stay when this daemon ends; the next one finds the page again by its name. CPU clocks are left
 * alone. Not for a program that waits until a moment of the clock (Python does): the kernel knows no offset. */
__asm__(".pushsection .rodata\n.balign 64\npadclk_0:\n"
        ".ascii \"PADCLOCK\"\npadclk_sec: .quad 0\npadclk_nsec: .quad 0\npadclk_usec: .quad 0\n"
        "padclk_cg: movl $228, %eax\nsyscall\ntestl %eax, %eax\njnz 1f\n"
        "testl %edi, %edi\njs 1f\ncmpl $2, %edi\nje 1f\ncmpl $3, %edi\nje 1f\n"
        "movq padclk_sec(%rip), %rdx\nsubq %rdx, (%rsi)\nmovq padclk_nsec(%rip), %rdx\nsubq %rdx, 8(%rsi)\n"
        "jns 1f\naddq $1000000000, 8(%rsi)\nsubq $1, (%rsi)\n1: ret\n"
        "padclk_gt: movl $96, %eax\nsyscall\ntestl %eax, %eax\njnz 1f\ntestq %rdi, %rdi\njz 1f\n"
        "movq padclk_sec(%rip), %rdx\nsubq %rdx, (%rdi)\nmovq padclk_usec(%rip), %rdx\nsubq %rdx, 8(%rdi)\n"
        "jns 1f\naddq $1000000, 8(%rdi)\nsubq $1, (%rdi)\n1: ret\n"
        "padclk_ti: pushq %rdi\nxorl %edi, %edi\nmovl $201, %eax\nsyscall\npopq %rdi\n"
        "subq padclk_sec(%rip), %rax\ntestq %rdi, %rdi\njz 1f\nmovq %rax, (%rdi)\n1: ret\n"
        "padclk_1:\n.popsection\n");
extern const char padclk_0[], padclk_1[], padclk_cg[], padclk_gt[], padclk_ti[];
static int vd_pid; static ul vd_page;

/* With the program frozen. 1: a thread stands on the spot, try again. -1: not this vDSO, never again. */
static int clock_patch(struct proc *g)
{
    static const struct { const char *name; const char *to; } want[] = {
        { "__vdso_clock_gettime", padclk_cg }, { "__vdso_gettimeofday", padclk_gt }, { "__vdso_time", padclk_ti } };
    static unsigned char v[65536]; ul at[3] = { 0, 0, 0 }, va = 0, vn = 0, page = 0, sym = 0, str = 0, end = 0, dyn = 0;
    struct map *m; int n = 0, i, j, k, todo = 0; char magic[8];
    if (vd_page) return 0;
    if (!(m = read_maps(g->pid, &n))) return 1;
    for (i = 0; i < n; i++) {
        if (!strcmp(m[i].name, "[vdso]")) { va = m[i].a; vn = m[i].b - m[i].a; }
        else if (m[i].b - m[i].a == PAGE && !m[i].ino && m[i].pr[2] == 'x' && game_reads(g, m[i].a, magic, 8)
                 && !memcmp(magic, padclk_0, 8)) page = m[i].a;
    }
    free(m);
    if (!va || vn > sizeof v || !game_reads(g, va, v, vn) || memcmp(v, "\177ELF\2", 5)) return -1;
    {
        const Elf64_Ehdr *e = (void *)v; const Elf64_Phdr *p = (void *)(v + e->e_phoff);
        if (e->e_phoff + e->e_phnum * sizeof *p > vn) return -1;
        for (i = 0; i < e->e_phnum; i++) if (p[i].p_type == PT_DYNAMIC) { dyn = p[i].p_offset; end = dyn + p[i].p_filesz; }
        if (!dyn || end > vn) return -1;
        for (; dyn + sizeof(Elf64_Dyn) <= end; dyn += sizeof(Elf64_Dyn)) {
            const Elf64_Dyn *d = (void *)(v + dyn);
            if (d->d_tag == DT_SYMTAB) sym = d->d_un.d_ptr; else if (d->d_tag == DT_STRTAB) str = d->d_un.d_ptr;
            else if (d->d_tag == DT_NULL) break;
        }
        if (!sym || str <= sym || str >= vn) return -1;         /* the names come after the symbols */
        for (; sym + sizeof(Elf64_Sym) <= str; sym += sizeof(Elf64_Sym)) {
            const Elf64_Sym *s = (void *)(v + sym);
            for (k = 0; k < 3; k++)
                if (str + s->st_name < vn - 32 && !strcmp((char *)v + str + s->st_name, want[k].name)
                    && s->st_value && s->st_value < vn - 16) at[k] = s->st_value;
        }
    }
    if (!at[0]) return -1;
    for (k = 0; k < 3; k++) for (i = 0; i < 3; i++)             /* room for the jump */
        if (at[k] && i != k && at[i] > at[k] && at[i] - at[k] < 12) return -1;
    for (k = 0; k < 3; k++) if (at[k] && (v[at[k]] != 0x48 || v[at[k] + 1] != 0xb8 || v[at[k] + 10] != 0xff)) todo = 1;
    if (!todo && page) { vd_page = page; return 0; }
    for (j = 0; j < g->nl; j++) {
        struct user_regs_struct r;
        if (!g->live[j] || ptrace(PTRACE_GETREGS, g->live[j], 0, &r)) return 1;
        for (k = 0; k < 3; k++) if (at[k] && r.rip > va + at[k] && r.rip < va + at[k] + 12) return 1;
    }
    if (!page) {
        long r = inject(g, g->pid, SYS_mmap, 0, PAGE, PROT_READ | PROT_WRITE | PROT_EXEC,
                        MAP_PRIVATE | MAP_ANONYMOUS, -1, 0, 0);
        if (r <= 0 || !game_writes(g, (ul)r, padclk_0, (size_t)(padclk_1 - padclk_0))) return -1;
        page = (ul)r;
    } else {        /* a loaded save: criu gave it a fresh vDSO, and its clock must not step back to the old one */
        static const long long zero[3];
        if (!game_writes(g, page + 8, zero, sizeof zero)) return -1;
    }
    for (k = 0; k < 3; k++) if (at[k]) {
        unsigned char jump[12] = { 0x48, 0xb8, 0, 0, 0, 0, 0, 0, 0, 0, 0xff, 0xe0 };
        ul to = page + (ul)(want[k].to - padclk_0);
        memcpy(jump + 2, &to, 8);
        if (!game_writes(g, va + at[k], jump, sizeof jump)) return -1;
    }
    vd_page = page;
    say("%s: its clock goes back with it", g->comm);
    return 0;
}

static int clock_mine(void)
{
    int i, r;
    for (i = 0; vd_pid && i < MAXM; i++) if (mem[i].used && mem[i].g.pid == vd_pid) {
        r = clock_patch(&mem[i].g);
        if (r < 0) { say("%s: its clock will show the undone time", mem[i].g.comm); vd_pid = 0; r = 0; }
        return r;
    }
    return 0;
}

/* The run is that of the picture again, the page too: what is undone on top of what was undone then. */
static void clock_back(double by)
{
    int i; long long t[3], ns;
    for (i = 0; vd_page && i < MAXM; i++) if (mem[i].used && mem[i].g.pid == vd_pid) {
        if (!game_reads(&mem[i].g, vd_page + 8, t, sizeof t)) return;
        ns = t[0] * 1000000000LL + t[1] + (long long)(by * 1e6);
        t[0] = ns / 1000000000LL; t[1] = ns % 1000000000LL; t[2] = t[1] / 1000;
        game_writes(&mem[i].g, vd_page + 8, t, sizeof t);
    }
}

/* A wait until a fixed moment: that moment is as much later as the run stood still. */
static void deadline(struct proc *g, struct th *t, double by)
{
    struct user_regs_struct *r = &t->r; struct timespec ts; ul at = 0; long nr, rx = (long)r->rax;
    if ((long)r->orig_rax >= 0 && (rx == -512 || rx == -513 || rx == -514 || rx == -516)) nr = (long)r->orig_rax;
    else if ((long)r->orig_rax == -1 && r->rax < 500) nr = rx;      /* put to run again: read_thread */
    else return;
    if (nr == SYS_futex) {
        int op = (int)r->rsi & 0x7f;
        if (op == 9 || op == 11 || op == 6 || op == 13) at = r->r10;
    } else if (nr == SYS_clock_nanosleep && (r->rsi & 1)) at = r->rdx;
    if (!at || !game_reads(g, at, &ts, sizeof ts)) return;
    ts.tv_sec += (time_t)(by / 1000);
    ts.tv_nsec += (long)((by - (double)(long)(by / 1000) * 1000.0) * 1e6);
    if (ts.tv_nsec >= 1000000000L) { ts.tv_nsec -= 1000000000L; ts.tv_sec++; }
    game_writes(g, at, &ts, sizeof ts);
}

static double play(double at, double idle, unsigned credit) { return at - idle - (double)credit; }
static double play_now(void) { return play(now(), held_ms, clk ? clk[3] : 0); }

/* -1: could not, nothing changed. -2: went wrong half way. */
static int rewind_to(int k)
{
    struct gsnap *s; double t0 = now(), back, by; char why[300] = "";
    int i, j, bad = 0, ended = 0, made = 0, changed = 0; long pages = 0;
    double p = play_now();
    if (sw) sw->rw_busy = 1;
    if (stop_group()) return -1;
    /* The one asked for, else the nearest that can be gone back to. */
    {
        int d, n0 = k, ok = 0;
        for (d = 0; d < nring && !ok; d++) {
            int c[2] = { n0 - d, n0 + d };
            for (i = 0; i < (d ? 2 : 1) && !ok; i++)
                if (c[i] >= 0 && c[i] < nring
                    && p - play(ring[c[i]]->at, ring[c[i]]->idle, ring[c[i]]->credit) >= 1000) {
                    ok = can_go(ring[c[i]], why, sizeof why);
                    if (ok) k = c[i]; else say("not to that one: %s", why);
                }
        }
        if (!ok) {
            for (i = 0; i < MAXM; i++) if (mem[i].used) waits_again(&mem[i].g);
            let_all_go();
            return -1;
        }
    }
    s = ring[k];
    back = p - play(s->at, s->idle, s->credit);

    for (i = 0; i < s->nm; i++) {
        struct proc *g = &mem[s->m[i]].g; struct psnap *q = &s->p[i];
        struct span *fresh = 0; int nfresh = 0, n; long badp = 0;
        char *keep = calloc((size_t)q->nt + 1, 1);
        ended += threads_end(g, q, keep);
        if ((ul)inject(g, g->pid, SYS_brk, 0, 0, 0, 0, 0, 0, 0) != q->brk)
            inject(g, g->pid, SYS_brk, (long)q->brk, 0, 0, 0, 0, 0, 0);
        n = maps_back(g, q, 0, &fresh, &nfresh);
        if (n < 0) bad++; else changed += n;
        pages += copy_pages(g, q, fresh, nfresh, &badp);
        free(fresh);
        if (badp) { bad++; say("%s: %ld stretches of memory did not come back", g->comm, badp); }
        if (files_back(g, q, 1)) bad++;
        for (j = 0; j < q->nt; j++) if (!keep[j]) {
            int is = 0, was = q->t[j].tid, a, b;
            if (thread_back(g, &q->t[j], &is)) { bad++; say("%s: thread %d did not come back", g->comm, was); }
            else made++;
            for (a = 0; is && a < nring; a++) for (b = 0; b < ring[a]->nm; b++)
                if (ring[a]->m[b] == s->m[i]) renumber(&ring[a]->p[b], was, is);
        }
        free(keep);
    }
    for (i = 0; i < s->ns; i++)
        if (!s->s[i].bad && !game_writes(&mem[s->s[i].m].g, s->s[i].a, s->s[i].data, s->s[i].len)) bad++;
    if (objects_back(s)) bad++;
    partners_back(s);

    /* THE CLOCK: the time of the picture, less a hair so it never steps back. */
    by = now() - s->at;
    for (i = 0; i < s->nm; i++) {
        struct proc *g = &mem[s->m[i]].g; struct psnap *q = &s->p[i];
        for (j = 0; j < q->nt; j++) { deadline(g, &q->t[j], by); if (regs_back(&q->t[j])) bad++; }
        for (j = 0; j < g->nl; j++) g->sig_of[j] = 0;       /* of a time that is undone */
    }
    clock_back(now() - s->at - 1);
    while (nring > k + 1) drop_at(nring - 1);
    held_ms = s->idle;
    if (clk) clk[3] = s->credit + (unsigned)(now() - s->at) - 1;
    else held_ms = s->idle + (now() - s->at) - 1;
    if (sw) { sw->rw_to = s->id; sw->rw_back_ms = (unsigned)back; __sync_synchronize(); sw->rw_gen++; }
    __sync_synchronize();
    tell_busy(0);
    let_all_go();
    ctl->back_ms = (unsigned)back;
    say("back %.1f s in %.0f ms (%d programs, %.1f MB, %d map changes, %d threads ended, %d made)%s",
        back / 1000, now() - t0, s->nm, (double)pages / 256.0, changed, ended, made,
        bad ? " - NOT CLEANLY" : "");
    return bad ? -2 : 0;
}

/* The one closest to ten seconds of play ago (padrewind.c). */
static int pick(double p)
{
    int i, best = -1; double bd = 0;
    for (i = 0; i < nring; i++) {
        double age = p - play(ring[i]->at, ring[i]->idle, ring[i]->credit);
        double d = age > back_ms ? age - back_ms : back_ms - age;
        if (age < 1000) continue;
        if (best < 0 || d < bd) { best = i; bd = d; }
    }
    return best;
}

/* ---------------------------------------------------------------- main */

static void *map_block(const char *p, size_t n, int make)
{
    int fd = open(p, O_RDWR | (make ? O_CREAT : 0) | O_CLOEXEC, 0666); void *m;
    if (fd < 0) return 0;
    if (make) { if (ftruncate(fd, (off_t)n)) { close(fd); return 0; } fchmod(fd, 0666); }
    m = mmap(0, n, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    close(fd);
    return m == MAP_FAILED ? 0 : m;
}

#ifdef RW_SRC
/* what it was built from (build.sh; tests/test_pad2735_rewind_group.py compares) */
static const char src_tag[] __attribute__((used)) = RW_SRC;
#endif

int main(int argc, char **argv)
{
    struct sigaction sa; int i, low = 0; unsigned seen; double next, last, wait_ms = 0;
    int held = 0;
    if (argc < 2) { fprintf(stderr, "usage: rwgroup <control file> [--ns PID] [--member PID] [--clock BLOCK] [--leave NAME] [--wait MS] [--now FILE]... [--back FILE]... [--vdso PID] [--gl RING] [--feed FEED] [--sw PADSW]\n"); return 2; }
    ctl_path = argv[1];
    for (i = 2; i + 1 < argc; i += 2) {
        if (!strcmp(argv[i], "--ns")) ns_pid = atoi(argv[i + 1]);
        else if (!strcmp(argv[i], "--member") && ngiven < MAXM) given[ngiven++] = atoi(argv[i + 1]);
        else if (!strcmp(argv[i], "--clock")) clk_path = argv[i + 1];
        else if (!strcmp(argv[i], "--leave") && nleave < 16) leave[nleave++] = argv[i + 1];
        else if (!strcmp(argv[i], "--wait")) wait_ms = atof(argv[i + 1]);
        else if (!strcmp(argv[i], "--back") && nfback < MAXFB) fback[nfback++] = argv[i + 1];
        else if (!strcmp(argv[i], "--vdso")) vd_pid = atoi(argv[i + 1]);
        else if (!strcmp(argv[i], "--now")) {
            if (stays_now(argv[i + 1])) { say("no %s: %s", argv[i + 1], strerror(errno)); return 1; }
        } else if (!strcmp(argv[i], "--gl") || !strcmp(argv[i], "--feed") || !strcmp(argv[i], "--sw")) {
            char w = argv[i][2];
            void *m = map_block(argv[i + 1], w == 'g' ? PADGL_HDR_BYTES : w == 'f' ? sizeof *feed : sizeof *sw, 0);
            if (!m || stays_now(argv[i + 1])) { say("no %s: %s", argv[i + 1], strerror(errno)); return 1; }
            if (w == 'g') gl = m; else if (w == 'f') feed = m; else sw = m;
        }
        else { fprintf(stderr, "rwgroup: what is %s?\n", argv[i]); return 2; }
    }
    step_ms = envd("PAD_REWIND_STEP_MS", step_ms);
    back_ms = envd("PAD_REWIND_BACK_MS", back_ms);
    depth = (int)envd("PAD_REWIND_DEPTH", depth);
    if (depth < 2) depth = 2;
    if (depth > MAXSNAP - 1) depth = MAXSNAP - 1;
    memset(&sa, 0, sizeof sa);
    sa.sa_handler = on_quit;
    sigaction(SIGTERM, &sa, 0); sigaction(SIGINT, &sa, 0);
    setvbuf(stderr, 0, _IOLBF, 0);
    ctl = map_block(ctl_path, sizeof *ctl, 1);
    if (!ctl) { say("no control file %s: %s", ctl_path, strerror(errno)); return 1; }
    if (clk_path && (!(clk = map_block(clk_path, 32, 0)) || clk[0] != 0x50533353u)) {
        say("no clock block %s", clk_path);
        return 1;
    }
    ctl->magic = MAGIC; ctl->pid = (unsigned)getpid(); ctl->busy = 0; ctl->avail_ms = 0;
    if (clk_path) stays_now(clk_path);
    if (sw) { next_id = sw->rw_snap + 1; sw->rw_busy = 0; }
    if (gl) { frame0 = gl->frame_seq; gl->rw_oldest = next_id; }
    seen = asked();
    last = now(); next = last + wait_ms;

    while (!quit) {
        double t; unsigned want;
        nap(10);
        t = now();
        { int h = is_held(); if (h && held) held_ms += t - last; held = h; }
        last = t;
        for (i = 0; i < MAXM; i++) if (mem[i].used && !member_alive(i)) { drop_dead(); member_drop(i); }
        if (ns_pid && kill(ns_pid, 0)) { say("the run has ended"); break; }
        if (!ns_pid && !members()) { say("the run has ended"); break; }
        want = asked();
        if (want != seen) {
            int k;
            seen = want;                                /* two at once are one */
            if (sw && sw->paused) {                     /* played on from ten seconds ago */
                double end = now() + 1500;
                sw->pause_req++;
                while (sw->paused && now() < end) nap(2);
                if (sw->paused) { tell_none(); continue; }
            }
            k = off || held ? -1 : pick(play_now());
            if (k < 0) { tell_none(); say("nothing to go back to"); continue; }
            tell_busy(1);
            k = rewind_to(k);
            tell_busy(0);
            if (k == -1) tell_none(); else ctl->gen++;
            if (k == -2) { say("Rewind is off for the rest of this run"); drop_all(); off = 1; }
            last = now(); next = last + step_ms;
        }
        {
            double a = nring ? play_now() - play(ring[0]->at, ring[0]->idle, ring[0]->credit) : 0;
            tell_avail(!off, a > 0 ? (unsigned)a : 0);
        }
        if (off || held || t < next) continue;
        if (sw && (sw->paused || sw->stop_want)) continue;
        /* Not while it boots, and not without a renderer that can undo. */
        if (gl && (!gl->rw_host || gl->frame_seq - frame0 < 300)) continue;
        {
            long mb = mem_avail_mb(); int r;
            next = now() + step_ms;
            while (nring > 1 && mb < 2500) {
                if (!low) { low = 1; say("memory is low (%ld MB) - keeping less", mb); }
                drop_at(0);
                mb = mem_avail_mb();
            }
            if (mb < 1200) { drop_all(); continue; }
            r = take_snapshot();
            last = now();
            if (r == 1) { next = now() + 300; continue; }
            if (r < 0) {
                if (++fails >= 5) { say("pictures keep failing - Rewind is off for this run"); drop_all(); off = 1; }
            } else fails = 0;
            /* A big run stands still longer for its picture: then less often,
             * about one part in a hundred at most. */
            if (!r) {
                double k = ctl->freeze_us / 10.0;
                next = now() + (k > 2 * step_ms ? 2 * step_ms : k > step_ms ? k : step_ms);
            }
        }
    }
    /* Leave the run as a save state needs to find it: no copies, none waiting to
     * be collected (criu cannot dump a tree it does not own). */
    tell_avail(0, 0);
    drop_all();
    quit = 0;
    if (!is_held() && !stop_group()) {
        for (i = 0; i < MAXM; i++) if (mem[i].used) { reap_children(&mem[i].g); waits_again(&mem[i].g); }
        let_all_go();
    }
    ctl->pid = 0;
    return 0;
}
