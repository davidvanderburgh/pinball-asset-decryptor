/* rwproc.h - REWIND, the half that knows one process (PAD-2547, PAD-2735).
 *
 * Freeze a running program for a few ms, keep a copy-on-write picture of it (a
 * forked child that is never run), and later put the LIVE program back to what
 * that picture holds: pages, mappings, files, threads, registers. Two programs
 * are built on it:
 *   spike2_emu/padrewind.c   the Stern rigs: one game, and the renderer's and
 *                            the video decoder's own way back
 *   rewind/rwgroup.c         every other rig: all the programs of a run at once,
 *                            with what is on its way between them
 *
 * IT MUST NEVER HURT THE GAME: whatever fails while a picture is taken lets the
 * program go as it was.
 *
 * x86-64 only: it writes registers and steps a `syscall` instruction.
 */
#ifndef PAD_RWPROC_H
#define PAD_RWPROC_H
#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif
#include <dirent.h>
#include <elf.h>
#include <errno.h>
#include <fcntl.h>
#include <sched.h>
#include <signal.h>
#include <stdarg.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/prctl.h>
#include <sys/ptrace.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <sys/uio.h>
#include <sys/user.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>
#include <linux/sched.h>

typedef unsigned long ul;
typedef unsigned long long u64;

#define PAGE        4096ul
#define MAXT        1024
#define MAXMAPS     30000
#define MAXFD       2048
#define SCR_NAME    3072            /* where the scratch page holds "padsnap" */

#ifndef SYS_pidfd_open
#define SYS_pidfd_open 434
#endif
#ifndef SYS_pidfd_getfd
#define SYS_pidfd_getfd 438
#endif
#ifndef SYS_clone3
#define SYS_clone3 435
#endif
#ifndef SYS_rseq
#define SYS_rseq 334
#endif
#define PT_GET_RSEQ 0x420f          /* PTRACE_GET_RSEQ_CONFIGURATION */

struct rseq_conf { u64 ptr; unsigned size, sig, flags, pad; };

/* What a thread has in the kernel that its registers do not say. Asked for with
 * injected syscalls, so only for a thread that is new; twice, because one caught
 * in its first microseconds has not set them yet. */
struct tinfo {
    int tid, nst, seen, live; ul ctid, rob, ss[3];
    struct rseq_conf rq; char comm[17];
};

struct th {
    int tid;
    struct user_regs_struct r;
    unsigned char *xs; size_t xl;
    u64 mask;
    struct tinfo i;
};
struct map { ul a, b; char pr[5]; ul off; ul ino; unsigned maj, min; char name[256]; };
struct fdrec { int fd; unsigned flags; long long pos; char link[256]; };

/* A picture of one process. */
struct psnap {
    int child, nst;                 /* its number here, and the game's own    */
    struct th *t; int nt;
    struct map *m; int nm;
    struct fdrec *f; int nf;
    ul brk;
};

/* A running process we can rewind. */
struct proc {
    int pid;
    u64 born;                       /* start time: a number can be used again */
    char comm[17];
    int memfd;
    ul sysinsn, scratch;
    struct tinfo info[MAXT * 2]; int ninfo;
    int live[MAXT], sig_of[MAXT], owed[MAXT], nl;  /* owed: told to stop, not seen stopped yet */
    int reap[256], nreap;           /* copies that ended, by the game's own number */
    int again;                      /* run an interrupted wait again          */
};

static volatile sig_atomic_t quit;
static const char *rw_tag = "rewind";

/* ---------------------------------------------------------------- small */

static double now(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec * 1e3 + t.tv_nsec / 1e6;
}
static void nap(double ms)
{
    struct timespec t;
    t.tv_sec = (time_t)(ms / 1000);
    t.tv_nsec = (long)((ms - t.tv_sec * 1000.0) * 1e6);
    nanosleep(&t, 0);
}
static void say(const char *f, ...)
{
    va_list a;
    fprintf(stderr, "[%s] ", rw_tag);
    va_start(a, f); vfprintf(stderr, f, a); va_end(a);
    fputc('\n', stderr);
}
static void on_quit(int s) { (void)s; quit = 1; }
static double envd(const char *n, double d)
{ const char *v = getenv(n); return v && *v ? atof(v) : d; }

static int game_reads(struct proc *g, ul at, void *to, size_t n)
{ return pread(g->memfd, to, n, (off_t)at) == (ssize_t)n; }
static int game_writes(struct proc *g, ul at, const void *from, size_t n)
{ return pwrite(g->memfd, from, n, (off_t)at) == (ssize_t)n; }

static long mem_avail_mb(void)
{
    char l[128]; long kb = -1;
    FILE *f = fopen("/proc/meminfo", "r");
    while (f && fgets(l, sizeof l, f))
        if (sscanf(l, "MemAvailable: %ld", &kb) == 1) break;
    if (f) fclose(f);
    return kb < 0 ? 1 << 20 : kb / 1024;
}

static int proc_text(int p, const char *what, char *to, size_t n)
{
    char f[64]; int fd, k;
    snprintf(f, sizeof f, "/proc/%d/%s", p, what);
    fd = open(f, O_RDONLY | O_CLOEXEC);
    k = fd < 0 ? 0 : (int)read(fd, to, n - 1);
    if (fd >= 0) close(fd);
    to[k > 0 ? k : 0] = 0;
    return k > 0 ? k : 0;
}

/* The number a process or thread has in its own (innermost) namespace. */
static int own_number(int p)
{
    char b[4096], *q;
    if (!proc_text(p, "status", b, sizeof b) || !(q = strstr(b, "\nNSpid:"))) return 0;
    q += 7;
    q[strcspn(q, "\n")] = 0;
    return atoi(strrchr(q, '\t') ? strrchr(q, '\t') : q);
}

/* ---------------------------------------------------------------- ptrace */

/* Wait for one thread to stop. 1 stopped (*st), 0 gone, -1 not in time. */
static int wait_stop(int tid, int *st, double ms)
{
    double end = now() + ms;
    for (;;) {
        int r = waitpid(tid, st, __WALL | WNOHANG);
        if (r == tid) return WIFSTOPPED(*st) ? 1 : 0;
        if (r < 0 && errno != EINTR) return 0;
        if (now() > end) return -1;
        nap(0.02);
    }
}

/* A signal on its way in is handed on when we let go. */
static int sig_in(int st) { return !(st >> 16) && WSTOPSIG(st) != SIGTRAP ? WSTOPSIG(st) : 0; }

/* Let every thread play on. One that has not stopped yet cannot be let go: it
 * is ours until it has stopped once, and one we forgot would stay stopped for
 * good (PAD-2704: the game's watchdog then ended the game). So the others go at
 * once and each of those as soon as it stops. */
static void let_go(struct proc *g)
{
    int i, st, r, left;
    for (i = 0; i < g->nl; i++)
        if (g->live[i] && !g->owed[i]) {
            ptrace(PTRACE_DETACH, g->live[i], 0, (void *)(long)g->sig_of[i]);
            g->live[i] = 0;
        }
    do {
        for (left = i = 0; i < g->nl; i++) {
            if (!g->live[i]) continue;
            r = waitpid(g->live[i], &st, __WALL | WNOHANG);
            if (r == 0 || (r < 0 && errno == EINTR)) { left = 1; continue; }
            if (r > 0 && WIFSTOPPED(st))
                ptrace(PTRACE_DETACH, g->live[i], 0, (void *)(long)sig_in(st));
            g->live[i] = 0;
        }
        if (left) nap(0.2);
    } while (left && !quit);                 /* our own end lets go of the rest */
    g->nl = 0;
}

/* Tell the threads we do not have yet to stop. How many there were, -1 if the
 * program cannot be taken. */
static int stop_ask(struct proc *g)
{
    char p[64]; DIR *d; struct dirent *e; int i, got = 0, had = g->nl;
    snprintf(p, sizeof p, "/proc/%d/task", g->pid);
    d = opendir(p);
    if (!d) return -1;
    while ((e = readdir(d))) {
        int t = atoi(e->d_name), have = 0;
        if (!t) continue;
        for (i = 0; i < had; i++) if (g->live[i] == t) { have = 1; break; }
        if (have) continue;
        if (g->nl == MAXT) { say("too many threads"); got = -1; break; }
        if (ptrace(PTRACE_SEIZE, t, 0, 0)) {
            if (errno == ESRCH) continue;              /* it has just ended   */
            say("cannot take thread %d of %s: %s", t, g->comm, strerror(errno));
            got = -1;
            break;
        }
        ptrace(PTRACE_INTERRUPT, t, 0, 0);
        g->live[g->nl] = t; g->sig_of[g->nl] = 0; g->owed[g->nl] = 1; g->nl++;
        got++;
    }
    closedir(d);
    return got;
}

/* See each of them stopped. -1: one is stuck in the kernel, try later. */
static int stop_wait(struct proc *g)
{
    int i, st;
    for (i = 0; i < g->nl; i++) {
        int r;
        if (!g->live[i] || !g->owed[i]) continue;
        r = wait_stop(g->live[i], &st, 400);
        if (r == 0) { g->live[i] = 0; continue; }
        if (r < 0) {
            say("thread %d of %s did not stop in time", g->live[i], g->comm);
            return -1;
        }
        g->owed[i] = 0;
        g->sig_of[i] = sig_in(st);
    }
    return 0;
}

static int has_leader(const struct proc *g)
{
    int i;
    for (i = 0; i < g->nl; i++) if (g->live[i] == g->pid) return 1;
    return 0;
}

/* Freeze every thread, including the ones that appear while we do it. */
static int stop_all(struct proc *g)
{
    int r;
    g->nl = 0;
    while ((r = stop_ask(g)) > 0)
        if (stop_wait(g)) { r = -1; break; }
    if (r == 0 && has_leader(g)) return 0;
    let_go(g);
    return -1;
}

/* Run one syscall in a stopped thread. *born is the thread or process it made. */
static long inject(struct proc *g, int tid, long nr, long a, long b, long c, long d,
                   long e, long f, int *born)
{
    struct user_regs_struct o, r;
    u64 all = ~0ULL, old = 0;
    long ret; int st;
    if (ptrace(PTRACE_GETREGS, tid, 0, &o)) return -ESRCH;
    r = o;
    r.orig_rax = -1; r.rip = g->sysinsn; r.rax = nr;
    r.rdi = a; r.rsi = b; r.rdx = c; r.r10 = d; r.r8 = e; r.r9 = f;
    ptrace(PTRACE_GETSIGMASK, tid, 8, &old);
    ptrace(PTRACE_SETSIGMASK, tid, 8, &all);
    if (ptrace(PTRACE_SETREGS, tid, 0, &r)) return -ESRCH;
    ptrace(PTRACE_SINGLESTEP, tid, 0, 0);
    for (;;) {
        int ev;
        if (waitpid(tid, &st, __WALL) < 0) {
            if (errno == EINTR) continue;
            return -ESRCH;
        }
        if (!WIFSTOPPED(st)) return 0;                 /* SYS_exit           */
        ev = st >> 16;
        if (ev == PTRACE_EVENT_CLONE || ev == PTRACE_EVENT_FORK) {
            ul m = 0;
            ptrace(PTRACE_GETEVENTMSG, tid, 0, &m);
            if (born) *born = (int)m;
            ptrace(PTRACE_SINGLESTEP, tid, 0, 0);
            continue;
        }
        if (ev) { ptrace(PTRACE_SINGLESTEP, tid, 0, 0); continue; }
        break;
    }
    ptrace(PTRACE_GETREGS, tid, 0, &r);
    ret = (long)r.rax;
    ptrace(PTRACE_SETREGS, tid, 0, &o);
    ptrace(PTRACE_SETSIGMASK, tid, 8, &old);
    return ret;
}

/* ---------------------------------------------------------------- /proc */

static ul hex(const char **p)
{
    ul v = 0; int c;
    for (;; ++*p) {
        c = **p;
        if (c >= '0' && c <= '9') v = v << 4 | (ul)(c - '0');
        else if (c >= 'a' && c <= 'f') v = v << 4 | (ul)(c - 'a' + 10);
        else return v;
    }
}

static struct map *read_maps(int p, int *n)
{
    char f[64], *l = 0; size_t c = 0; int k = 0, room = 2048;
    struct map *m; FILE *h;
    *n = 0;
    snprintf(f, sizeof f, "/proc/%d/maps", p);
    h = fopen(f, "r");
    if (!h) return 0;
    m = malloc(sizeof *m * (size_t)room);
    while (m && k < MAXMAPS && getline(&l, &c, h) > 0) {
        const char *q = l; struct map *x; size_t len;
        if (k == room) {
            struct map *more = realloc(m, sizeof *m * (size_t)(room *= 2));
            if (!more) break;
            m = more;
        }
        /* By hand: a program may have thousands, and it waits for us. */
        x = &m[k];
        x->a = hex(&q); if (*q++ != '-') continue;
        x->b = hex(&q); if (*q++ != ' ') continue;
        memcpy(x->pr, q, 4); x->pr[4] = 0; q += 5;
        x->off = hex(&q); q++;
        x->maj = (unsigned)hex(&q); q++;
        x->min = (unsigned)hex(&q); q++;
        x->ino = strtoul(q, (char **)&q, 10);
        while (*q == ' ') q++;
        len = strcspn(q, "\n");
        if (len > sizeof x->name - 1) len = sizeof x->name - 1;
        memcpy(x->name, q, len); x->name[len] = 0;
        k++;
    }
    fclose(h); free(l);
    if (!m || !k) { free(m); return 0; }
    *n = k;
    return m;
}

/* The kernel's own pages: never ours to copy, unmap or map. */
static int kernel_map(const struct map *m)
{
    return !strncmp(m->name, "[v", 2) || m->a > 0x7ffffffffffful;
}
static int anon_map(const struct map *m)
{ return m->pr[3] == 'p' && (!m->name[0] || m->name[0] == '['); }

static int prot_of(const struct map *m)
{
    return (m->pr[0] == 'r' ? PROT_READ : 0) | (m->pr[1] == 'w' ? PROT_WRITE : 0)
         | (m->pr[2] == 'x' ? PROT_EXEC : 0);
}

/* A `syscall` instruction in the program's own code. In a FILE's mapping: the
 * code an emulator translates is executable too, and is rewritten under us. */
static int find_syscall(struct proc *g)
{
    int n, i; struct map *m = read_maps(g->pid, &n);
    g->sysinsn = 0;
    for (i = 0; m && i < n && !g->sysinsn; i++) {
        size_t len = m[i].b - m[i].a, j; unsigned char *b;
        if (m[i].pr[2] != 'x' || m[i].name[0] != '/') continue;
        b = malloc(len);
        if (b && game_reads(g, m[i].a, b, len))
            for (j = 0; j + 1 < len; j++)
                if (b[j] == 0x0f && b[j + 1] == 0x05) { g->sysinsn = m[i].a + j; break; }
        free(b);
    }
    free(m);
    return g->sysinsn != 0;
}

static struct tinfo *thread_info(struct proc *g, int tid)
{
    struct tinfo *t = 0; int i; size_t rl;
    for (i = 0; i < g->ninfo; i++) if (g->info[i].tid == tid) { t = &g->info[i]; break; }
    if (!t) {
        if (g->ninfo == MAXT * 2) return 0;
        t = &g->info[g->ninfo++];
        memset(t, 0, sizeof *t);
        t->tid = tid;
        t->nst = own_number(tid);
    }
    t->live = 1;
    if (t->seen >= 2) return t;
    t->seen++;
    inject(g, tid, SYS_prctl, 40 /* PR_GET_TID_ADDRESS */, (long)g->scratch, 0, 0, 0, 0, 0);
    game_reads(g, g->scratch, &t->ctid, 8);
    inject(g, tid, SYS_sigaltstack, 0, (long)g->scratch, 0, 0, 0, 0, 0);
    game_reads(g, g->scratch, t->ss, 24);
    syscall(SYS_get_robust_list, tid, &t->rob, &rl);
    ptrace(PT_GET_RSEQ, tid, sizeof t->rq, &t->rq);
    i = proc_text(tid, "comm", t->comm, sizeof t->comm);
    while (i > 0 && t->comm[i - 1] == '\n') t->comm[--i] = 0;
    return t;
}

/* A wait that was cut short by our freeze and would tell the program so: run
 * again from its start instead. Most waits the kernel takes up again itself;
 * these it does not, and a game's Python takes the answer for an error. */
static int cut_short(const struct user_regs_struct *r)
{
    return (long)r->rax == -EINTR && (long)r->orig_rax >= 0
        && r->orig_rax != SYS_close && r->orig_rax != SYS_connect;
}

static int read_thread(struct proc *g, int tid, struct th *t)
{
    static unsigned char xs[65536];
    struct iovec v = { xs, sizeof xs };
    struct tinfo *i;
    memset(t, 0, sizeof *t);
    t->tid = tid;
    if (ptrace(PTRACE_GETREGS, tid, 0, &t->r)
        || ptrace(PTRACE_GETREGSET, tid, NT_X86_XSTATE, &v)
        || ptrace(PTRACE_GETSIGMASK, tid, 8, &t->mask)) return -1;
    if (g->again && cut_short(&t->r)) {
        t->r.rax = t->r.orig_rax; t->r.rip -= 2; t->r.orig_rax = -1;
        ptrace(PTRACE_SETREGS, tid, 0, &t->r);
    }
    t->xs = malloc(v.iov_len);
    if (!t->xs) return -1;
    memcpy(t->xs, xs, v.iov_len); t->xl = v.iov_len;
    i = thread_info(g, tid);
    if (!i) return -1;
    t->i = *i;
    return 0;
}

/* The same for a freeze that keeps nothing. */
static void waits_again(struct proc *g)
{
    int i; struct user_regs_struct r;
    for (i = 0; g->again && i < g->nl; i++)
        if (g->live[i] && !ptrace(PTRACE_GETREGS, g->live[i], 0, &r) && cut_short(&r)) {
            r.rax = r.orig_rax; r.rip -= 2; r.orig_rax = -1;
            ptrace(PTRACE_SETREGS, g->live[i], 0, &r);
        }
}

/* ---------------------------------------------------------------- pictures */

/* Take up a process. 0, or -1 with the reason said. */
static int proc_open(struct proc *g, int pid)
{
    char f[64], b[600], *q; int n;
    memset(g, 0, sizeof *g);
    g->pid = pid; g->memfd = -1;
    n = proc_text(pid, "comm", g->comm, sizeof g->comm);
    while (n > 0 && g->comm[n - 1] == '\n') g->comm[--n] = 0;
    if (proc_text(pid, "stat", b, sizeof b) && (q = strrchr(b, ')')))
        sscanf(q + 1, " %*c %*d %*d %*d %*d %*d %*u %*u %*u %*u %*u %*u %*u %*d %*d %*d %*d %*d %*d %llu",
               &g->born);
    snprintf(f, sizeof f, "/proc/%d/mem", pid);
    g->memfd = open(f, O_RDWR | O_CLOEXEC);
    if (g->memfd < 0 || !find_syscall(g)) {
        say("cannot read %s (%s)", g->comm, strerror(errno));
        if (g->memfd >= 0) close(g->memfd);
        g->memfd = -1;
        return -1;
    }
    return 0;
}

static void psnap_free(struct proc *g, struct psnap *s)
{
    int i;
    if (s->child) {
        int st;
        kill(s->child, SIGKILL);
        while (waitpid(s->child, &st, __WALL) < 0 && errno == EINTR) ;
        /* The game is its parent and never waits for it: it does, through us,
         * at the next freeze (reap_children). */
        if (g && g->nreap < (int)(sizeof g->reap / sizeof g->reap[0]))
            g->reap[g->nreap++] = s->nst;
    }
    for (i = 0; i < s->nt; i++) free(s->t[i].xs);
    free(s->t); free(s->m); free(s->f);
    memset(s, 0, sizeof *s);
}

/* The copies that have ended are the game's to collect: those and no others, a
 * program waits for its own children itself. */
static void reap_children(struct proc *g)
{
    while (g->nreap) {
        int n = g->reap[--g->nreap];
        if (n) inject(g, g->pid, SYS_wait4, n, 0, __WALL | WNOHANG, 0, 0, 0, 0);
    }
}

static void fd_link(int p, int fd, char *to, size_t n)
{
    char f[64]; ssize_t k;
    snprintf(f, sizeof f, "/proc/%d/fd/%d", p, fd);
    k = readlink(f, to, n - 1);
    to[k < 0 ? 0 : k] = 0;
}

static void read_positions(struct proc *g, struct psnap *s, int links)
{
    char p[64], b[512]; DIR *d; struct dirent *e;
    s->f = calloc(MAXFD, sizeof *s->f);
    snprintf(p, sizeof p, "/proc/%d/fd", g->pid);
    d = opendir(p);
    while (s->f && d && (e = readdir(d)) && s->nf < MAXFD) {
        struct fdrec *f = &s->f[s->nf];
        if (e->d_name[0] == '.') continue;
        f->fd = atoi(e->d_name);
        snprintf(p, sizeof p, "fdinfo/%d", f->fd);
        if (!proc_text(g->pid, p, b, sizeof b) || sscanf(b, "pos: %lld flags: %o", &f->pos, &f->flags) < 1)
            f->pos = 0;
        if (links) fd_link(g->pid, f->fd, f->link, sizeof f->link);
        s->nf++;
    }
    if (d) closedir(d);
}

/* Everything of the frozen process that is read before it may go on. */
static int psnap_read(struct proc *g, struct psnap *s, int links)
{
    int i;
    s->t = calloc((size_t)(g->nl ? g->nl : 1), sizeof *s->t);
    if (!s->t) return -1;
    if (!g->scratch) {
        long at = inject(g, g->pid, SYS_mmap, 0, PAGE, PROT_READ | PROT_WRITE,
                         MAP_PRIVATE | MAP_ANONYMOUS, -1, 0, 0);
        if (at <= 0 || !game_writes(g, (ul)at + SCR_NAME, "padsnap", 8)) return -1;
        g->scratch = (ul)at;
    }
    for (i = 0; i < g->ninfo; i++) g->info[i].live = 0;
    for (i = 0; i < g->nl; i++)
        if (g->live[i] && read_thread(g, g->live[i], &s->t[s->nt++])) return -1;
    for (i = 0; i < g->ninfo; )
        if (!g->info[i].live) g->info[i] = g->info[--g->ninfo]; else i++;
    reap_children(g);
    s->brk = (ul)inject(g, g->pid, SYS_brk, 0, 0, 0, 0, 0, 0, 0);
    read_positions(g, s, links);
    return s->f ? 0 : -1;
}

/* The copy itself. No exit signal: a child the game never hears about. */
static int psnap_fork(struct proc *g, struct psnap *s)
{
    int born = 0; long r;
    ptrace(PTRACE_SETOPTIONS, g->pid, 0, PTRACE_O_TRACECLONE | PTRACE_O_TRACEFORK);
    r = inject(g, g->pid, SYS_clone, 0, 0, 0, 0, 0, 0, &born);
    ptrace(PTRACE_SETOPTIONS, g->pid, 0, 0);
    if (!born) { say("%s could not fork (%ld)", g->comm, r); return -1; }
    s->child = born;
    s->nst = (int)r;
    return 0;
}

/* The rest is the copy's to answer, with the game playing on. */
static int psnap_settle(struct proc *g, struct psnap *s)
{
    int st;
    if (wait_stop(s->child, &st, 1000) != 1) { say("the copy did not stop"); return -1; }
    ptrace(PTRACE_SETOPTIONS, s->child, 0, PTRACE_O_EXITKILL);
    /* Everything on the rig knows the game by its name. */
    inject(g, s->child, SYS_prctl, 15 /* PR_SET_NAME */, (long)(g->scratch + SCR_NAME),
           0, 0, 0, 0, 0);
    s->m = read_maps(s->child, &s->nm);
    if (!s->m) { say("cannot read the copy's maps"); return -1; }
    return 0;
}

/* ---------------------------------------------------------------- going back */

static int same_backing(const struct map *x, const struct map *y, ul at)
{
    if (anon_map(x) && anon_map(y)) return 1;
    return x->pr[3] == y->pr[3] && !strcmp(x->name, y->name)
        && x->off + (at - x->a) == y->off + (at - y->a);
}

/* A shared segment whose name is gone (System V): the copy still holds it. */
static int sysv_map(const struct map *m) { return !strncmp(m->name, "/SYSV", 5); }

/* One stretch the snapshot has and the game no longer does. */
static int map_back(struct proc *g, const struct map *q, ul a, ul b)
{
    long r; int pid = g->pid;
    if (sysv_map(q)) {
        r = inject(g, pid, SYS_shmat, (long)q->ino, (long)a,
                   040000 /* SHM_REMAP */ | (q->pr[1] == 'w' ? 0 : 010000), 0, 0, 0, 0);
    } else if (q->pr[3] == 's') {
        long fd;
        game_writes(g, g->scratch, q->name, strlen(q->name) + 1);
        fd = inject(g, pid, SYS_openat, AT_FDCWD, (long)g->scratch,
                    q->pr[1] == 'w' ? O_RDWR : O_RDONLY, 0, 0, 0, 0);
        if (fd < 0) return -1;
        r = inject(g, pid, SYS_mmap, (long)a, (long)(b - a), prot_of(q),
                   MAP_SHARED | MAP_FIXED, fd, (long)(q->off + (a - q->a)), 0);
        inject(g, pid, SYS_close, fd, 0, 0, 0, 0, 0, 0);
    } else {
        /* A private file mapping comes back as plain memory with the same
         * bytes: copy_pages reads every page of it from the snapshot. */
        r = inject(g, pid, SYS_mmap, (long)a, (long)(b - a), prot_of(q),
                   MAP_PRIVATE | MAP_ANONYMOUS | MAP_FIXED | MAP_NORESERVE,
                   -1, 0, 0);
    }
    return r == (long)a ? 0 : -1;
}

/* Walk both lists together, one stretch at a time. dry: only say whether it can
 * be done. *fresh gets the stretches that had to be mapped anew. */
struct span { ul a, b; };
static int maps_back(struct proc *g, struct psnap *s, int dry, struct span **fresh, int *nfresh)
{
    int n, i = 0, j = 0, changed = 0, bad = 0, pid = g->pid;
    struct map *m = read_maps(pid, &n);
    ul at = 0;
    if (!m) return -1;
    while (i < n || j < s->nm) {
        const struct map *x = i < n ? &m[i] : 0, *q = j < s->nm ? &s->m[j] : 0;
        ul a, b; int in_x, in_q;
        if (x && x->b <= at) { i++; continue; }
        if (q && q->b <= at) { j++; continue; }
        a = ~0ul;
        if (x) a = x->a > at ? x->a : at;
        if (q) { ul c = q->a > at ? q->a : at; if (c < a) a = c; }
        in_x = x && x->a <= a; in_q = q && q->a <= a;
        b = ~0ul;
        if (x) b = in_x ? x->b : x->a;
        if (q) { ul c = in_q ? q->b : q->a; if (c < b) b = c; }
        at = b;
        if ((in_x && kernel_map(x)) || (in_q && kernel_map(q))) continue;
        if (in_x && !in_q) {
            changed++;
            if (!dry && inject(g, pid, SYS_munmap, (long)a, (long)(b - a), 0, 0, 0, 0, 0))
                bad++;
            continue;
        }
        if (in_x && same_backing(x, q, a)) {
            if (strncmp(x->pr, q->pr, 3)) {
                changed++;
                if (!dry && inject(g, pid, SYS_mprotect, (long)a, (long)(b - a),
                                   prot_of(q), 0, 0, 0, 0)) bad++;
            }
            continue;
        }
        changed++;
        if (dry) {
            if (q->pr[3] == 's'
                && (sysv_map(q) ? a != q->a || b != q->b
                                : q->name[0] != '/' || strstr(q->name, "(deleted)") != 0))
                bad++;
            continue;
        }
        if (map_back(g, q, a, b)) {
            say("%s: %lx-%lx %s did not come back", g->comm, a, b, q->name);
            bad++; continue;
        }
        *fresh = realloc(*fresh, sizeof **fresh * (size_t)(*nfresh + 1));
        (*fresh)[*nfresh].a = a; (*fresh)[*nfresh].b = b; ++*nfresh;
    }
    free(m);
    return bad ? -1 : changed;
}

#define PM_KEEP(e)  ((e) & ~(3ULL << 55))      /* not soft-dirty / exclusive  */
#define PM_PRESENT(e) ((e) >> 62)              /* in memory or in swap        */
#define PM_FILE(e)  (((e) >> 61) & 1)

/* Do these two entries hold the same bytes? The same frame does. So do two that
 * are both the file's own page, or not read yet: a fork does not copy those. */
static int same_page(u64 a, u64 b)
{
    if (PM_KEEP(a) == PM_KEEP(b)) return 1;
    return (!PM_PRESENT(a) || PM_FILE(a)) && (!PM_PRESENT(b) || PM_FILE(b));
}

static long copy_pages(struct proc *g, struct psnap *s, const struct span *fresh, int nfresh,
                       long *bad)
{
    enum { N = 1 << 16 };
    static u64 A[N], B[N];
    static char buf[1 << 20];
    char f[64]; int pa, pb, mb, j, k; long pages = 0;
    snprintf(f, sizeof f, "/proc/%d/pagemap", g->pid);   pa = open(f, O_RDONLY | O_CLOEXEC);
    snprintf(f, sizeof f, "/proc/%d/pagemap", s->child); pb = open(f, O_RDONLY | O_CLOEXEC);
    snprintf(f, sizeof f, "/proc/%d/mem", s->child);     mb = open(f, O_RDONLY | O_CLOEXEC);
    if (pa < 0 || pb < 0 || mb < 0) { *bad = 1; goto out; }
    for (j = 0; j < s->nm; j++) {
        struct map *q = &s->m[j]; ul a;
        if (q->pr[3] == 's' || kernel_map(q)) continue;
        for (a = q->a; a < q->b; a += (ul)N * PAGE) {
            ul np = (q->b - a) / PAGE, x = 0;
            if (np > N) np = N;
            if (pread(pa, A, np * 8, (off_t)(a / PAGE * 8)) != (ssize_t)(np * 8)
                || pread(pb, B, np * 8, (off_t)(a / PAGE * 8)) != (ssize_t)(np * 8)) {
                ++*bad; continue;
            }
            /* A stretch we just mapped as plain memory holds nothing of the
             * file it stood for: read it all. */
            for (k = 0; k < nfresh && !anon_map(q); k++) {
                ul lo = fresh[k].a > a ? fresh[k].a : a, y;
                ul hi = fresh[k].b < a + np * PAGE ? fresh[k].b : a + np * PAGE;
                for (y = lo; y < hi; y += PAGE) {
                    A[(y - a) / PAGE] = 0; B[(y - a) / PAGE] = 1ULL << 63;
                }
            }
            while (x < np) {
                ul y; size_t len;
                if (same_page(A[x], B[x])) { x++; continue; }
                for (y = x; y < np && y - x < sizeof buf / PAGE
                            && !same_page(A[y], B[y]); y++) ;
                len = (y - x) * PAGE;
                if (pread(mb, buf, len, (off_t)(a + x * PAGE)) != (ssize_t)len
                    || !game_writes(g, a + x * PAGE, buf, len)) ++*bad;
                pages += (long)(y - x);
                x = y;
            }
        }
    }
out:
    if (pa >= 0) close(pa);
    if (pb >= 0) close(pb);
    if (mb >= 0) close(mb);
    return pages;
}

/* The snapshot's fd table: positions back, closed files back, new ones shut. */
/* A line the game has let go of since, and that has a name of its own (a serial
 * line, a FIFO): the same one, opened again. */
static int can_reopen(struct proc *g, const char *w)
{
    char p[400]; struct stat st;
    if (w[0] != '/') return 0;
    snprintf(p, sizeof p, "/proc/%d/root%s", g->pid, w);
    return !stat(p, &st) && (S_ISFIFO(st.st_mode) || (S_ISCHR(st.st_mode) && !strncmp(w, "/dev/pts/", 9)));
}
static long open_again(struct proc *g, struct fdrec *f)
{
    long t;
    if (!can_reopen(g, f->link) || !game_writes(g, g->scratch, f->link, strlen(f->link) + 1)) return -1;
    t = inject(g, g->pid, SYS_openat, AT_FDCWD, (long)g->scratch,
               (f->flags & O_ACCMODE) | O_NOCTTY | O_NONBLOCK | (f->flags & O_CLOEXEC), 0, 0, 0, 0);
    if (t >= 0) inject(g, g->pid, SYS_fcntl, t, F_SETFL, f->flags & (O_NONBLOCK | O_APPEND), 0, 0, 0, 0);
    return t;
}

static int files_back(struct proc *g, struct psnap *s, int quiet)
{
    char p[64], l[256]; DIR *d; struct dirent *e; int i, bad = 0, nch = 0, pid = g->pid;
    int extra[MAXFD], nx = 0, top = 0; long pf = -1;
    for (i = 0; i < s->nf; i++) if (s->f[i].fd > top) top = s->f[i].fd;
    for (i = 0; i < s->nf; i++) {
        struct fdrec *f = &s->f[i];
        if (!f->link[0]) continue;
        fd_link(pid, f->fd, l, sizeof l);
        if (strcmp(l, f->link)) {
            long t;
            if (pf < 0) {
                /* Out of the way: the lowest free number may be one that has
                 * to come back. */
                long low = inject(g, pid, SYS_pidfd_open, s->nst, 0, 0, 0, 0, 0, 0);
                if (low >= 0) {
                    pf = inject(g, pid, SYS_fcntl, low, F_DUPFD_CLOEXEC, top + 1, 0, 0, 0, 0);
                    inject(g, pid, SYS_close, low, 0, 0, 0, 0, 0, 0);
                }
            }
            t = pf < 0 ? -1 : inject(g, pid, SYS_pidfd_getfd, pf, f->fd, 0, 0, 0, 0, 0);
            if (t < 0) t = open_again(g, f);
            if (t < 0) { bad++; say("file %d (%s) did not come back", f->fd, f->link); continue; }
            if (t != f->fd) {
                if (inject(g, pid, SYS_dup3, t, f->fd, 0, 0, 0, 0, 0) < 0) bad++;
                inject(g, pid, SYS_close, t, 0, 0, 0, 0, 0, 0);
            }
            nch++;
        }
        if (f->link[0] == '/' && strncmp(f->link, "/dev/", 5)
            && !strstr(f->link, "/dump/") && strncmp(f->link, "/proc/", 6)) {
            char b[512]; long long at;
            snprintf(p, sizeof p, "fdinfo/%d", f->fd);
            if (proc_text(pid, p, b, sizeof b) && sscanf(b, "pos: %lld", &at) == 1 && at == f->pos)
                continue;
            inject(g, pid, SYS_lseek, f->fd, (long)f->pos, SEEK_SET, 0, 0, 0, 0);
        }
    }
    if (pf >= 0) inject(g, pid, SYS_close, pf, 0, 0, 0, 0, 0, 0);
    snprintf(p, sizeof p, "/proc/%d/fd", pid);
    d = opendir(p);
    while (d && (e = readdir(d))) {
        int fd = atoi(e->d_name), have = e->d_name[0] == '.';
        for (i = 0; i < s->nf && !have; i++) have = s->f[i].fd == fd;
        if (!have && nx < MAXFD) extra[nx++] = fd;
    }
    if (d) closedir(d);
    for (i = 0; i < nx; i++) inject(g, pid, SYS_close, extra[i], 0, 0, 0, 0, 0, 0);
    if ((nch || nx) && !quiet) say("files: %d put back, %d shut", nch, nx);
    return bad;
}

/* A program that is not root may not name the number a new thread gets. Then we
 * set the number its namespace gave out last, from inside that namespace: with a
 * helper of our own there, started while we are still small. */
static int num_to = -1, num_from = -1, num_pid;
static void number_helper(int pid)
{
    int a[2], b[2], fd, n; char p[64];
    if (num_pid || pipe2(a, O_CLOEXEC) || pipe2(b, O_CLOEXEC)) return;
    num_pid = fork();
    if (!num_pid) {
        close(a[1]); close(b[0]);
        snprintf(p, sizeof p, "/proc/%d/ns/pid", pid);
        fd = open(p, O_RDONLY | O_CLOEXEC);
        if (fd < 0 || setns(fd, CLONE_NEWPID)) _exit(1);
        n = fork();
        if (n) _exit(n < 0);
        prctl(PR_SET_NAME, "padsnap");
        while (read(a[0], &n, sizeof n) == (ssize_t)sizeof n) {
            FILE *h = fopen("/proc/sys/kernel/ns_last_pid", "w");
            int bad = !h || fprintf(h, "%d", n) < 0;
            if (h && fclose(h)) bad = 1;
            if (write(b[1], &bad, sizeof bad) != (ssize_t)sizeof bad) break;
        }
        _exit(0);
    }
    close(a[0]); close(b[1]);
    if (num_pid > 0) waitpid(num_pid, 0, 0);
    num_to = a[1]; num_from = b[0];
}
static int last_number(int n)
{
    int bad = 1;
    if (num_to < 0 || write(num_to, &n, sizeof n) != (ssize_t)sizeof n
        || read(num_from, &bad, sizeof bad) != (ssize_t)sizeof bad) return -1;
    return bad ? -1 : 0;
}

/* A thread that has ended since: made again, with the number it had. *now_tid is
 * its number out here; the caller puts that in the other pictures that have it. */
static int thread_back(struct proc *g, struct th *t, int *now_tid)
{
    struct clone_args ca; int want = t->i.nst, born = 0, st, pid = g->pid, k, tries; long r;
    memset(&ca, 0, sizeof ca);
    ca.flags = CLONE_VM | CLONE_FS | CLONE_FILES | CLONE_SIGHAND | CLONE_THREAD
             | CLONE_SYSVSEM | CLONE_CHILD_CLEARTID;
    ca.child_tid = t->i.ctid;
    ca.stack = g->scratch + 2048; ca.stack_size = 512;
    ca.set_tid = g->scratch + 512; ca.set_tid_size = 1;
    game_writes(g, g->scratch + 512, &want, 4);
    ptrace(PTRACE_SETOPTIONS, pid, 0, PTRACE_O_TRACECLONE);
    game_writes(g, g->scratch, &ca, sizeof ca);
    r = inject(g, pid, SYS_clone3, (long)g->scratch, sizeof ca, 0, 0, 0, 0, &born);
    for (tries = 0; tries < 50 && !born && r == -EPERM && !last_number(want - 1); tries++) {
        ca.set_tid = 0; ca.set_tid_size = 0;
        game_writes(g, g->scratch, &ca, sizeof ca);
        r = inject(g, pid, SYS_clone3, (long)g->scratch, sizeof ca, 0, 0, 0, 0, &born);
        if (born && (int)r != want && tries < 49) {     /* another program was given the number in between */
            if (wait_stop(born, &st, 1000) != 1) return -1;
            ptrace(PTRACE_SETOPTIONS, born, 0, 0);
            inject(g, born, SYS_exit, 0, 0, 0, 0, 0, 0, 0);
            born = 0; r = -EPERM;
        }
    }
    ptrace(PTRACE_SETOPTIONS, pid, 0, 0);
    if (!born || g->nl == MAXT) { say("a thread could not be made (%ld)", r); return -1; }
    if (wait_stop(born, &st, 1000) != 1) return -1;
    ptrace(PTRACE_SETOPTIONS, born, 0, 0);
    g->live[g->nl] = born; g->sig_of[g->nl] = 0; g->owed[g->nl] = 0; g->nl++;
    inject(g, born, SYS_set_robust_list, (long)t->i.rob, 24, 0, 0, 0, 0, 0);
    game_writes(g, g->scratch, t->i.ss, 24);
    inject(g, born, SYS_sigaltstack, (long)g->scratch, 0, 0, 0, 0, 0, 0);
    if (t->i.rq.ptr)
        inject(g, born, SYS_rseq, (long)t->i.rq.ptr, t->i.rq.size, 0, t->i.rq.sig, 0, 0, 0);
    game_writes(g, g->scratch, t->i.comm, sizeof t->i.comm);
    inject(g, born, SYS_prctl, 15, (long)g->scratch, 0, 0, 0, 0, 0);
    for (k = 0; k < g->ninfo; k++) if (g->info[k].tid == t->tid) g->info[k].tid = born;
    *now_tid = born;
    if ((int)r != want) { say("a thread came back as %ld, not %d", r, want); return -1; }
    return 0;
}

/* The same thread in every snapshot that has it. */
static void renumber(struct psnap *s, int was, int is)
{
    int j;
    for (j = 0; j < s->nt; j++) if (s->t[j].tid == was) s->t[j].tid = is;
}

static int regs_back(struct th *t)
{
    struct user_regs_struct r = t->r; long rx = (long)r.rax;
    struct iovec v = { t->xs, t->xl };
    /* Caught inside a syscall: run that syscall again from its start. */
    if ((long)r.orig_rax >= 0
        && (rx == -512 || rx == -513 || rx == -514 || rx == -516)) {
        r.rax = r.orig_rax; r.rip -= 2;
    }
    r.orig_rax = -1;
    return ptrace(PTRACE_SETREGS, t->tid, 0, &r)
        || ptrace(PTRACE_SETREGSET, t->tid, NT_X86_XSTATE, &v)
        || ptrace(PTRACE_SETSIGMASK, t->tid, 8, &t->mask) ? -1 : 0;
}

/* End the threads the snapshot does not know; keep[] marks those it does. */
static int threads_end(struct proc *g, struct psnap *s, char *keep)
{
    int i, j, ended = 0;
    for (i = 0; i < g->nl; i++) {
        int have = 0;
        if (!g->live[i]) continue;
        for (j = 0; j < s->nt; j++) if (s->t[j].tid == g->live[i]) { have = 1; keep[j] = 1; break; }
        if (have) continue;
        inject(g, g->live[i], SYS_exit, 0, 0, 0, 0, 0, 0, 0);
        g->live[i] = 0; ended++;
    }
    return ended;
}

#endif
