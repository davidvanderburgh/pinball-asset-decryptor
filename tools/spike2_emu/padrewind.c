/* padrewind.c - REWIND: take a running game back about ten seconds (PAD-2547).
 *
 *   padrewind <dump dir>           (root; watch.sh starts it, PAD_REWIND=1)
 *
 * A save state (savestate.sh, criu) cannot do this: it freezes the game for
 * seconds, writes 1.2 GB and brings back a NEW process with a renderer that has
 * to be rebuilt around it. Rewind keeps the process. Every 2.5 s this freezes
 * the game with ptrace for a few ms, makes it fork, and lets it go. The forked
 * child is never run: it is a copy-on-write picture of the game's memory, and
 * it costs only the pages the game changes afterwards (13-21 MB each, measured
 * on Godzilla). A rewind freezes the LIVE process, copies back the pages that
 * differ, puts the threads, registers, mappings and file positions back, credits
 * the clock, and lets go. Nothing outside the game is restarted.
 *
 * WHAT LIVES OUTSIDE THE GAME'S MEMORY, and who takes it back:
 *   dump/padsw      here, field by field (padsw.h says which are the player's)
 *   dump/padled     here, whole: the lamps are the game's own output
 *   dump/padgl      padglhost: an undo log of the GL world, marked at the ring
 *                   position of every snapshot (padgl.h rw_*)
 *   dump/padvid     the header here; padvidhost.py decodes the frames again
 *   the ball helpers  ballfeed.py keeps its own state per rw_snap
 *   files the game wrote (audits, high scores) stay as they are, the same as a
 *                   loaded save state leaves them.
 *
 * IT MUST NEVER HURT THE GAME. Anything that fails while taking a snapshot lets
 * the game go as it was and, if it goes on failing, turns Rewind off with a line
 * in the log. A rewind checks what it can before it changes anything.
 *
 * x86-64 only: it writes registers and steps a `syscall` instruction.
 */
#define _GNU_SOURCE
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
#include <sys/ptrace.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <sys/uio.h>
#include <sys/user.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>
#include <linux/sched.h>

#include "padgl.h"
#include "padsw.h"
#include "padvid.h"

typedef unsigned long ul;
typedef unsigned long long u64;

#define PAGE        4096ul
#define MAXT        256
#define MAXMAPS     8000
#define MAXFD       512
#define MAXSH       32
#define MAXSNAP     40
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
struct tinfo { int tid, nst, seen, live; ul ctid, rob, ss[3]; };

struct th {
    int tid;
    struct user_regs_struct r;
    unsigned char *xs; size_t xl;
    u64 mask;
    struct tinfo i;
    struct rseq_conf rq;
    char comm[17];
};
struct map { ul a, b; char pr[5]; ul off; char name[256]; };
struct fdrec { int fd; long long pos; char link[256]; };
struct shr { ul a, len; char *data; char name[64]; };

struct snap {
    unsigned id;
    int child;
    double at;                      /* CLOCK_MONOTONIC ms, at the freeze      */
    unsigned paused_ms;             /* padsw's, at the freeze                 */
    struct th *t; int nt;
    struct map *m; int nm;
    struct fdrec *f; int nf;
    struct shr sh[MAXSH]; int nsh;
    ul brk;
    u64 gl_head, gl_frame;
    unsigned char sw[sizeof(struct padsw_shm)];
    unsigned char vid[sizeof(struct padvid_shm)];
    int has_vid;
};

static char dumpdir[400];
static volatile struct padsw_shm *sw;
static volatile padgl_hdr *gl;
static volatile struct padvid_shm *vid;
static int pid;                     /* the game, 0 = none found yet           */
static int memfd = -1;
static ul sysinsn, scratch;
static struct tinfo info[MAXT * 2]; static int ninfo;
static int live[MAXT], sig_of[MAXT], owed[MAXT], nl;   /* owed: told to stop, not seen stopped yet */
static struct snap *ring[MAXSNAP]; static int nring;
static struct shr shlist[MAXSH]; static int nshlist;    /* where, no data     */
static int reap[MAXSNAP * 2], nreap;
static unsigned next_id = 1;
static int fails, off;
static volatile sig_atomic_t quit;

static double step_ms = 2500, back_ms = 10000;
static int depth = 24;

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
    fputs("[rewind] ", stderr);
    va_start(a, f); vfprintf(stderr, f, a); va_end(a);
    fputc('\n', stderr);
}
static void on_quit(int s) { (void)s; quit = 1; }

static int game_reads(ul at, void *to, size_t n)
{ return pread(memfd, to, n, (off_t)at) == (ssize_t)n; }
static int game_writes(ul at, const void *from, size_t n)
{ return pwrite(memfd, from, n, (off_t)at) == (ssize_t)n; }

/* THE GAME'S CLOCK: real time less every credited ms (padsw.paused_ms). A pause
 * and a rewind both only move the credit, so an age taken here is an age in the
 * time the player played. */
static double play_ms(double at, unsigned paused) { return at - (double)paused; }

static long mem_avail_mb(void)
{
    char l[128]; long kb = -1;
    FILE *f = fopen("/proc/meminfo", "r");
    while (f && fgets(l, sizeof l, f))
        if (sscanf(l, "MemAvailable: %ld", &kb) == 1) break;
    if (f) fclose(f);
    return kb < 0 ? 1 << 20 : kb / 1024;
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
static void let_go(void)
{
    int i, st, r, left;
    for (i = 0; i < nl; i++)
        if (live[i] && !owed[i]) {
            ptrace(PTRACE_DETACH, live[i], 0, (void *)(long)sig_of[i]);
            live[i] = 0;
        }
    do {
        for (left = i = 0; i < nl; i++) {
            if (!live[i]) continue;
            r = waitpid(live[i], &st, __WALL | WNOHANG);
            if (r == 0 || (r < 0 && errno == EINTR)) { left = 1; continue; }
            if (r > 0 && WIFSTOPPED(st))
                ptrace(PTRACE_DETACH, live[i], 0, (void *)(long)sig_in(st));
            live[i] = 0;
        }
        if (left) nap(0.2);
    } while (left && !quit);                 /* our own end lets go of the rest */
    nl = 0;
}

/* Freeze every thread, including the ones that appear while we do it. */
static int stop_all(void)
{
    int again = 1, i, st;
    nl = 0;
    while (again) {
        char p[64]; DIR *d; struct dirent *e; int first = nl;
        again = 0;
        snprintf(p, sizeof p, "/proc/%d/task", pid);
        d = opendir(p);
        if (!d) { let_go(); return -1; }
        while ((e = readdir(d))) {
            int t = atoi(e->d_name), have = 0;
            if (!t) continue;
            for (i = 0; i < nl; i++) if (live[i] == t) have = 1;
            if (have) continue;
            if (nl == MAXT) { closedir(d); say("too many threads"); goto bad; }
            if (ptrace(PTRACE_SEIZE, t, 0, 0)) {
                if (errno == ESRCH) continue;          /* it has just ended   */
                say("cannot take thread %d: %s", t, strerror(errno));
                closedir(d); goto bad;
            }
            ptrace(PTRACE_INTERRUPT, t, 0, 0);
            live[nl] = t; sig_of[nl] = 0; owed[nl] = 1; nl++;
            again = 1;
        }
        closedir(d);
        for (i = first; i < nl; i++) {
            int r = wait_stop(live[i], &st, 400);
            if (r == 0) { live[i] = 0; continue; }
            if (r < 0) {                 /* stuck in the kernel: play on, try later */
                say("thread %d did not stop in time", live[i]);
                let_go();
                return -1;
            }
            owed[i] = 0;
            sig_of[i] = sig_in(st);
        }
    }
    for (i = 0; i < nl; i++) if (live[i] == pid) return 0;
bad:
    let_go();
    return -1;
}

/* Run one syscall in a stopped thread. *born is the thread or process it made. */
static long inject(int tid, long nr, long a, long b, long c, long d, long e,
                   long f, int *born)
{
    struct user_regs_struct o, r;
    u64 all = ~0ULL, old = 0;
    long ret; int st;
    if (ptrace(PTRACE_GETREGS, tid, 0, &o)) return -ESRCH;
    r = o;
    r.orig_rax = -1; r.rip = sysinsn; r.rax = nr;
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

static struct map *read_maps(int p, int *n)
{
    char f[64], *l = 0; size_t c = 0; int k = 0;
    struct map *m; FILE *h;
    *n = 0;
    snprintf(f, sizeof f, "/proc/%d/maps", p);
    h = fopen(f, "r");
    if (!h) return 0;
    m = malloc(sizeof *m * MAXMAPS);
    while (m && k < MAXMAPS && getline(&l, &c, h) > 0) {
        m[k].name[0] = 0;
        if (sscanf(l, "%lx-%lx %4s %lx %*s %*s %255[^\n]", &m[k].a, &m[k].b,
                   m[k].pr, &m[k].off, m[k].name) >= 4) k++;
    }
    fclose(h); free(l);
    if (!m || !k) { free(m); return 0; }
    m = realloc(m, sizeof *m * (size_t)k);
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

/* Shared memory the game writes and only the game's own state is in: copied
 * whole. The three rings with a second writer have rules of their own. */
static int shared_state(const struct map *m)
{
    if (m->pr[3] != 's' || m->pr[1] != 'w' || kernel_map(m)) return 0;
    if (!strstr(m->name, "/dump/") && !strstr(m->name, "/dev/shm/")) return 0;
    if (strstr(m->name, "/dump/padgl") || strstr(m->name, "/dump/padvid")
        || strstr(m->name, "/dump/padsw")) return 0;
    return m->b - m->a <= (16ul << 20);
}

/* A `syscall` instruction in the emulator's own code. In a FILE's mapping: the
 * translated code is executable too, and is rewritten under us. */
static int find_syscall(void)
{
    int n, i; struct map *m = read_maps(pid, &n);
    sysinsn = 0;
    for (i = 0; m && i < n && !sysinsn; i++) {
        size_t len = m[i].b - m[i].a, j; unsigned char *b;
        if (m[i].pr[2] != 'x' || m[i].name[0] != '/') continue;
        b = malloc(len);
        if (b && game_reads(m[i].a, b, len))
            for (j = 0; j + 1 < len; j++)
                if (b[j] == 0x0f && b[j + 1] == 0x05) { sysinsn = m[i].a + j; break; }
        free(b);
    }
    free(m);
    return sysinsn != 0;
}

static struct tinfo *thread_info(int tid)
{
    struct tinfo *t = 0; int i;
    char f[64], l[256]; size_t rl; FILE *h;
    for (i = 0; i < ninfo; i++) if (info[i].tid == tid) t = &info[i];
    if (!t) {
        if (ninfo == MAXT * 2) return 0;
        t = &info[ninfo++];
        memset(t, 0, sizeof *t);
        t->tid = tid;
        snprintf(f, sizeof f, "/proc/%d/status", tid);
        h = fopen(f, "r");
        while (h && fgets(l, sizeof l, h))
            if (!strncmp(l, "NSpid:", 6)) {
                char *q = strrchr(l, '\t');
                t->nst = atoi(q ? q : l + 6);
            }
        if (h) fclose(h);
    }
    t->live = 1;
    if (t->seen >= 2) return t;
    t->seen++;
    inject(tid, SYS_prctl, 40 /* PR_GET_TID_ADDRESS */, (long)scratch, 0, 0, 0, 0, 0);
    game_reads(scratch, &t->ctid, 8);
    inject(tid, SYS_sigaltstack, 0, (long)scratch, 0, 0, 0, 0, 0);
    game_reads(scratch, t->ss, 24);
    syscall(SYS_get_robust_list, tid, &t->rob, &rl);
    return t;
}

static int read_thread(int tid, struct th *t)
{
    static unsigned char xs[65536];
    struct iovec v = { xs, sizeof xs };
    struct tinfo *i; char f[64]; int fd, n;
    memset(t, 0, sizeof *t);
    t->tid = tid;
    if (ptrace(PTRACE_GETREGS, tid, 0, &t->r)
        || ptrace(PTRACE_GETREGSET, tid, NT_X86_XSTATE, &v)
        || ptrace(PTRACE_GETSIGMASK, tid, 8, &t->mask)) return -1;
    t->xs = malloc(v.iov_len);
    if (!t->xs) return -1;
    memcpy(t->xs, xs, v.iov_len); t->xl = v.iov_len;
    ptrace(PT_GET_RSEQ, tid, sizeof t->rq, &t->rq);
    i = thread_info(tid);
    if (!i) return -1;
    t->i = *i;
    snprintf(f, sizeof f, "/proc/%d/comm", tid);
    fd = open(f, O_RDONLY);
    n = fd < 0 ? 0 : (int)read(fd, t->comm, 16);
    if (fd >= 0) close(fd);
    while (n > 0 && t->comm[n - 1] == '\n') t->comm[--n] = 0;
    return 0;
}

/* ---------------------------------------------------------------- snapshots */

static void free_snap(struct snap *s)
{
    int i;
    if (!s) return;
    if (s->child) {
        int st;
        kill(s->child, SIGKILL);
        while (waitpid(s->child, &st, __WALL) < 0 && errno == EINTR) ;
        /* The game is its parent and never waits for it: it does, through us,
         * at the next freeze (reap_children). */
        if (nreap < (int)(sizeof reap / sizeof reap[0])) reap[nreap++] = s->child;
    }
    for (i = 0; i < s->nt; i++) free(s->t[i].xs);
    for (i = 0; i < s->nsh; i++) free(s->sh[i].data);
    free(s->t); free(s->m); free(s->f); free(s);
}

static void drop_oldest(void)
{
    free_snap(ring[0]);
    memmove(ring, ring + 1, sizeof ring[0] * (size_t)(--nring));
    if (gl) gl->rw_oldest = nring ? ring[0]->id : next_id;
}
static void drop_all(void) { while (nring) drop_oldest(); }

/* Which children have ended is the game's to collect; WNOHANG, any of them. */
static void reap_children(void)
{
    while (nreap) {
        if (inject(pid, SYS_wait4, -1, 0, __WALL | WNOHANG, 0, 0, 0, 0) <= 0) break;
        nreap--;
    }
    nreap = 0;
}

static void read_positions(struct snap *s)
{
    char p[64], b[128]; DIR *d; struct dirent *e;
    s->f = calloc(MAXFD, sizeof *s->f);
    snprintf(p, sizeof p, "/proc/%d/fd", pid);
    d = opendir(p);
    while (s->f && d && (e = readdir(d)) && s->nf < MAXFD) {
        int fd, n;
        if (e->d_name[0] == '.') continue;
        s->f[s->nf].fd = atoi(e->d_name);
        snprintf(p, sizeof p, "/proc/%d/fdinfo/%d", pid, s->f[s->nf].fd);
        fd = open(p, O_RDONLY);
        n = fd < 0 ? 0 : (int)read(fd, b, sizeof b - 1);
        if (fd >= 0) close(fd);
        b[n > 0 ? n : 0] = 0;
        if (sscanf(b, "pos: %lld", &s->f[s->nf].pos) != 1) s->f[s->nf].pos = 0;
        s->nf++;
    }
    if (d) closedir(d);
}

static void fd_link(int p, int fd, char *to, size_t n)
{
    char f[64]; ssize_t k;
    snprintf(f, sizeof f, "/proc/%d/fd/%d", p, fd);
    k = readlink(f, to, n - 1);
    to[k < 0 ? 0 : k] = 0;
}

static void list_shared(const struct map *m, int n)
{
    int i;
    nshlist = 0;
    for (i = 0; i < n && nshlist < MAXSH; i++)
        if (shared_state(&m[i])) {
            struct shr *q = &shlist[nshlist++];
            memset(q, 0, sizeof *q);
            q->a = m[i].a; q->len = m[i].b - m[i].a;
            snprintf(q->name, sizeof q->name, "%.63s", m[i].name);
        }
}
static int same_shared(const struct map *m, int n)
{
    int i, k = 0;
    for (i = 0; i < n; i++)
        if (shared_state(&m[i])) {
            if (k == nshlist || shlist[k].a != m[i].a
                || shlist[k].len != m[i].b - m[i].a) return 0;
            k++;
        }
    return k == nshlist;
}

/* Freeze the game at a moment a rewind can come back to: between two of the
 * renderer's commands (padgl.h emit_busy), and, when it will oblige, between two
 * frames. */
static int stop_between_frames(void)
{
    int tries;
    for (tries = 0; tries < 6; tries++) {
        double end = now() + 40;
        u64 f = gl->frame_seq;
        while (gl->frame_seq == f && now() < end) nap(0.1);
        if (stop_all()) return -1;
        if (!gl->emit_busy) return 0;
        let_go();
    }
    return 1;                       /* not this time; nothing is wrong        */
}

static int take_snapshot(void)
{
    struct snap *s; double t0, t1; int i, r, st;
    if (gl->rw_mark_ack != gl->rw_mark) return 1;     /* renderer is behind   */
    s = calloc(1, sizeof *s);
    if (!s) return -1;
    s->t = calloc(MAXT, sizeof *s->t);
    r = stop_between_frames();
    if (r) { free_snap(s); return r; }
    t0 = now();
    s->at = t0;
    s->paused_ms = sw->paused_ms;
    if (!scratch) {
        long at = inject(pid, SYS_mmap, 0, PAGE, PROT_READ | PROT_WRITE,
                         MAP_PRIVATE | MAP_ANONYMOUS, -1, 0, 0);
        if (at <= 0 || !game_writes((ul)at + SCR_NAME, "padsnap", 8)) goto bad;
        scratch = (ul)at;
    }
    for (i = 0; i < ninfo; i++) info[i].live = 0;
    for (i = 0; i < nl; i++)
        if (live[i] && read_thread(live[i], &s->t[s->nt++])) goto bad;
    for (i = 0; i < ninfo; )
        if (!info[i].live) info[i] = info[--ninfo]; else i++;
    reap_children();
    s->brk = (ul)inject(pid, SYS_brk, 0, 0, 0, 0, 0, 0, 0);
    if (!nshlist) {
        int n; struct map *m = read_maps(pid, &n);
        if (!m) goto bad;
        list_shared(m, n); free(m);
    }
    for (i = 0; i < nshlist; i++) {
        s->sh[i] = shlist[i];
        s->sh[i].data = malloc(shlist[i].len);
        s->nsh = i + 1;
        if (!s->sh[i].data || !game_reads(s->sh[i].a, s->sh[i].data, s->sh[i].len)) {
            nshlist = 0; goto bad;
        }
    }
    memcpy(s->sw, (const void *)sw, sizeof s->sw);
    if (vid) { memcpy(s->vid, (const void *)vid, sizeof s->vid); s->has_vid = 1; }
    s->gl_head = gl->head; s->gl_frame = gl->frame_seq;
    read_positions(s);

    ptrace(PTRACE_SETOPTIONS, pid, 0, PTRACE_O_TRACECLONE | PTRACE_O_TRACEFORK);
    /* No exit signal: a child the game never hears about. */
    i = 0;
    inject(pid, SYS_clone, 0, 0, 0, 0, 0, 0, &i);
    ptrace(PTRACE_SETOPTIONS, pid, 0, 0);
    if (!i) { say("the game could not fork"); goto bad; }
    s->child = i;
    s->id = next_id++;
    gl->rw_mark_pos = s->gl_head;
    __sync_synchronize();
    gl->rw_mark = s->id;
    sw->rw_snap = s->id;
    t1 = now();
    let_go();

    /* The rest is the child's to answer, with the game playing on. */
    if (wait_stop(s->child, &st, 1000) != 1) { say("the copy did not stop"); goto lost; }
    ptrace(PTRACE_SETOPTIONS, s->child, 0, PTRACE_O_EXITKILL);
    /* Everything on the rig knows the game by the name `game`. */
    inject(s->child, SYS_prctl, 15 /* PR_SET_NAME */, (long)(scratch + SCR_NAME),
           0, 0, 0, 0, 0);
    s->m = read_maps(s->child, &s->nm);
    if (!s->m) { say("cannot read the copy's maps"); goto lost; }
    if (!same_shared(s->m, s->nm)) {
        /* The game mapped something new: what we copied was the old list. */
        list_shared(s->m, s->nm);
        free_snap(s);
        gl->rw_oldest = nring ? ring[0]->id : next_id;
        return 1;
    }
    for (i = 0; i < s->nf; i++)
        fd_link(s->child, s->f[i].fd, s->f[i].link, sizeof s->f[i].link);
    if (nring == MAXSNAP) drop_oldest();
    ring[nring++] = s;
    while (nring > depth) drop_oldest();
    {
        static double sum, worst; static int n;
        double f = t1 - t0;
        sum += f; n++; if (f > worst) worst = f;
        if (n == 1 || n == 24) {
            say("%d snapshot%s, frozen %.1f ms each, %.1f at worst (%d threads, %d maps)",
                n, n == 1 ? "" : "s", sum / n, worst, s->nt, s->nm);
        }
        if (n == 24) { n = 0; sum = worst = 0; }
    }
    return 0;
bad:
    let_go();
lost:
    free_snap(s);
    return -1;
}

/* ---------------------------------------------------------------- rewind */

static int same_backing(const struct map *x, const struct map *y, ul at)
{
    if (anon_map(x) && anon_map(y)) return 1;
    return x->pr[3] == y->pr[3] && !strcmp(x->name, y->name)
        && x->off + (at - x->a) == y->off + (at - y->a);
}

/* One stretch the snapshot has and the game no longer does. */
static int map_back(const struct map *q, ul a, ul b)
{
    long r;
    if (q->pr[3] == 's') {
        long fd;
        game_writes(scratch, q->name, strlen(q->name) + 1);
        fd = inject(pid, SYS_openat, AT_FDCWD, (long)scratch,
                    q->pr[1] == 'w' ? O_RDWR : O_RDONLY, 0, 0, 0, 0);
        if (fd < 0) return -1;
        r = inject(pid, SYS_mmap, (long)a, (long)(b - a), prot_of(q),
                   MAP_SHARED | MAP_FIXED, fd, (long)(q->off + (a - q->a)), 0);
        inject(pid, SYS_close, fd, 0, 0, 0, 0, 0, 0);
    } else {
        /* A private file mapping comes back as plain memory with the same
         * bytes: copy_pages reads every page of it from the snapshot. */
        r = inject(pid, SYS_mmap, (long)a, (long)(b - a), prot_of(q),
                   MAP_PRIVATE | MAP_ANONYMOUS | MAP_FIXED | MAP_NORESERVE,
                   -1, 0, 0);
    }
    return r == (long)a ? 0 : -1;
}

/* Walk both lists together, one stretch at a time. dry: only say whether it can
 * be done. *fresh gets the stretches that had to be mapped anew. */
struct span { ul a, b; };
static int maps_back(struct snap *s, int dry, struct span **fresh, int *nfresh)
{
    int n, i = 0, j = 0, changed = 0, bad = 0;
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
            if (!dry && inject(pid, SYS_munmap, (long)a, (long)(b - a), 0, 0, 0, 0, 0))
                bad++;
            continue;
        }
        if (in_x && same_backing(x, q, a)) {
            if (strncmp(x->pr, q->pr, 3)) {
                changed++;
                if (!dry && inject(pid, SYS_mprotect, (long)a, (long)(b - a),
                                   prot_of(q), 0, 0, 0, 0)) bad++;
            }
            continue;
        }
        changed++;
        if (dry) {
            if (q->pr[3] == 's' && (q->name[0] != '/' || strstr(q->name, "(deleted)")))
                bad++;
            continue;
        }
        if (map_back(q, a, b)) { bad++; continue; }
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

static long copy_pages(struct snap *s, const struct span *fresh, int nfresh, long *bad)
{
    enum { N = 1 << 16 };
    static u64 A[N], B[N];
    static char buf[1 << 20];
    char f[64]; int pa, pb, mb, j, k; long pages = 0;
    snprintf(f, sizeof f, "/proc/%d/pagemap", pid);      pa = open(f, O_RDONLY);
    snprintf(f, sizeof f, "/proc/%d/pagemap", s->child); pb = open(f, O_RDONLY);
    snprintf(f, sizeof f, "/proc/%d/mem", s->child);     mb = open(f, O_RDONLY);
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
                    || !game_writes(a + x * PAGE, buf, len)) ++*bad;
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
static int files_back(struct snap *s)
{
    char p[64], l[256]; DIR *d; struct dirent *e; int i, bad = 0, nch = 0;
    int extra[MAXFD], nx = 0, top = 0; long pf = -1;
    for (i = 0; i < s->nf; i++) if (s->f[i].fd > top) top = s->f[i].fd;
    for (i = 0; i < s->nf; i++) {
        struct fdrec *f = &s->f[i];
        if (!f->link[0]) continue;
        fd_link(pid, f->fd, l, sizeof l);
        if (strcmp(l, f->link)) {
            long t;
            if (pf < 0) {
                int nst = 0; char b[256]; FILE *h;
                snprintf(p, sizeof p, "/proc/%d/status", s->child);
                h = fopen(p, "r");
                while (h && fgets(b, sizeof b, h))
                    if (!strncmp(b, "NSpid:", 6)) nst = atoi(strrchr(b, '\t') + 1);
                if (h) fclose(h);
                /* Out of the way: the lowest free number may be one that has to
                 * come back (PAD-2735). */
                {
                    long low = inject(pid, SYS_pidfd_open, nst, 0, 0, 0, 0, 0, 0);
                    if (low >= 0) {
                        pf = inject(pid, SYS_fcntl, low, F_DUPFD_CLOEXEC, top + 1, 0, 0, 0, 0);
                        inject(pid, SYS_close, low, 0, 0, 0, 0, 0, 0);
                    }
                }
            }
            t = pf < 0 ? -1 : inject(pid, SYS_pidfd_getfd, pf, f->fd, 0, 0, 0, 0, 0);
            if (t < 0) { bad++; say("file %d (%s) did not come back", f->fd, f->link); continue; }
            if (t != f->fd) {
                if (inject(pid, SYS_dup3, t, f->fd, 0, 0, 0, 0, 0) < 0) bad++;
                inject(pid, SYS_close, t, 0, 0, 0, 0, 0, 0);
            }
            nch++;
        }
        if (f->link[0] == '/' && strncmp(f->link, "/dev/", 5)
            && !strstr(f->link, "/dump/") && strncmp(f->link, "/proc/", 6))
            inject(pid, SYS_lseek, f->fd, (long)f->pos, SEEK_SET, 0, 0, 0, 0);
    }
    if (pf >= 0) inject(pid, SYS_close, pf, 0, 0, 0, 0, 0, 0);
    snprintf(p, sizeof p, "/proc/%d/fd", pid);
    d = opendir(p);
    while (d && (e = readdir(d))) {
        int fd = atoi(e->d_name), have = e->d_name[0] == '.';
        for (i = 0; i < s->nf && !have; i++) have = s->f[i].fd == fd;
        if (!have && nx < MAXFD) extra[nx++] = fd;
    }
    if (d) closedir(d);
    for (i = 0; i < nx; i++) inject(pid, SYS_close, extra[i], 0, 0, 0, 0, 0, 0);
    if (nch || nx) say("files: %d put back, %d shut", nch, nx);
    return bad;
}

/* A thread that has ended since: made again, with the number it had. */
static int thread_back(struct th *t)
{
    struct clone_args ca; int want = t->i.nst, born = 0, st;
    memset(&ca, 0, sizeof ca);
    ca.flags = CLONE_VM | CLONE_FS | CLONE_FILES | CLONE_SIGHAND | CLONE_THREAD
             | CLONE_SYSVSEM | CLONE_CHILD_CLEARTID;
    ca.child_tid = t->i.ctid;
    ca.stack = scratch + 2048; ca.stack_size = 512;
    ca.set_tid = scratch + 512; ca.set_tid_size = 1;
    game_writes(scratch, &ca, sizeof ca);
    game_writes(scratch + 512, &want, 4);
    ptrace(PTRACE_SETOPTIONS, pid, 0, PTRACE_O_TRACECLONE);
    inject(pid, SYS_clone3, (long)scratch, sizeof ca, 0, 0, 0, 0, &born);
    ptrace(PTRACE_SETOPTIONS, pid, 0, 0);
    if (!born || nl == MAXT) return -1;
    if (wait_stop(born, &st, 1000) != 1) return -1;
    ptrace(PTRACE_SETOPTIONS, born, 0, 0);
    live[nl] = born; sig_of[nl] = 0; owed[nl] = 0; nl++;
    inject(born, SYS_set_robust_list, (long)t->i.rob, 24, 0, 0, 0, 0, 0);
    game_writes(scratch, t->i.ss, 24);
    inject(born, SYS_sigaltstack, (long)scratch, 0, 0, 0, 0, 0, 0);
    if (t->rq.ptr)
        inject(born, SYS_rseq, (long)t->rq.ptr, t->rq.size, 0, t->rq.sig, 0, 0, 0);
    game_writes(scratch, t->comm, sizeof t->comm);
    inject(born, SYS_prctl, 15, (long)scratch, 0, 0, 0, 0, 0);
    /* The same thread in every snapshot that has it. */
    {
        int k, j, was = t->tid;
        for (k = 0; k < nring; k++)
            for (j = 0; j < ring[k]->nt; j++)
                if (ring[k]->t[j].tid == was) ring[k]->t[j].tid = born;
        for (k = 0; k < ninfo; k++) if (info[k].tid == was) info[k].tid = born;
    }
    return 0;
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

/* THE SWITCH BLOCK. The game's side of it goes back, and so do the balls (the
 * scripts' switches hold the trough). What the player's hands are doing now, the
 * pause and the speed stay: see padsw.h, one writer per field. */
static void switches_back(struct snap *s)
{
    const struct padsw_shm *o = (const struct padsw_shm *)s->sw;
    memcpy((void *)sw->scr_held, o->scr_held, sizeof o->scr_held);
    memcpy((void *)sw->mrg, o->mrg, sizeof o->mrg);
    sw->mrg_gen = o->mrg_gen;
    sw->tap_gen = o->tap_gen; sw->tap_id = o->tap_id; sw->tap_reads = o->tap_reads;
    sw->scr_src = 'u';
    __sync_synchronize();
    sw->scr_gen++;
}

/* THE VIDEO RING, in two steps with padvidhost.py (padvid.h, rewind_gen). A
 * channel that does not answer in time only shows a wrong frame, so neither
 * step waits long. */
static int video_wait(double ms, const char *what)
{
    double end = now() + ms; int c;
    for (c = 0; c < PADVID_CHANNELS; c++)
        while (vid->rewind_ack[c] != vid->rewind_gen) {
            if (now() > end) { say("video channel %d did not %s in time", c, what); return 0; }
            nap(0.2);
        }
    return 1;
}

static void video_stop(struct snap *s)
{
    if (!vid || !s->has_vid) return;
    __sync_synchronize();
    vid->rewind_gen = (vid->rewind_gen + 1) | 1;
}

/* The header of then, with the frames decoded ahead of the game forgotten:
 * their slots have been written over since. */
static void video_back(struct snap *s)
{
    const struct padvid_shm *o = (const struct padvid_shm *)s->vid;
    int c;
    if (!vid || !s->has_vid) return;
    video_wait(250, "stop");
    memcpy((void *)vid->ch, o->ch, sizeof o->ch);
    memcpy((void *)vid->start_ms, o->start_ms, sizeof o->start_ms);
    for (c = 0; c < PADVID_CHANNELS; c++)
        if (vid->ch[c].write_idx > vid->ch[c].read_idx) {
            vid->ch[c].write_idx = vid->ch[c].read_idx;
            vid->ch[c].eos = 0;
        }
    __sync_synchronize();
    vid->rewind_gen++;
}

/* -1: could not, nothing changed. -2: went wrong half way. */
static int rewind_to(int k)
{
    struct snap *s = ring[k]; struct span *fresh = 0;
    double t0 = now(), t1, t2, back;
    int i, j, nfresh = 0, bad = 0, ended = 0, made = 0, nm, keep[MAXT] = {0};
    long pages, badp = 0; unsigned u;
    back = play_ms(t0, sw->paused_ms) - play_ms(s->at, s->paused_ms);
    sw->rw_busy = 1;
    if (stop_all()) { sw->rw_busy = 0; return -1; }
    if (maps_back(s, 1, 0, 0) < 0) {
        say("cannot rewind to this one: the game has let go of memory only it can map");
        let_go(); sw->rw_busy = 0;
        return -1;
    }
    video_stop(s);

    for (i = 0; i < nl; i++) {
        int have = 0;
        if (!live[i]) continue;
        for (j = 0; j < s->nt; j++) if (s->t[j].tid == live[i]) { have = 1; keep[j] = 1; }
        if (have) continue;
        inject(live[i], SYS_exit, 0, 0, 0, 0, 0, 0, 0);
        live[i] = 0; ended++;
    }
    video_back(s);
    if ((ul)inject(pid, SYS_brk, 0, 0, 0, 0, 0, 0, 0) != s->brk)
        inject(pid, SYS_brk, (long)s->brk, 0, 0, 0, 0, 0, 0);
    nm = maps_back(s, 0, &fresh, &nfresh);
    if (nm < 0) bad++;
    t1 = now();
    pages = copy_pages(s, fresh, nfresh, &badp);
    free(fresh);
    if (badp) bad++;
    t2 = now();
    for (i = 0; i < s->nsh; i++)
        if (!game_writes(s->sh[i].a, s->sh[i].data, s->sh[i].len)) bad++;
    if (files_back(s)) bad++;
    for (j = 0; j < s->nt; j++)
        if (!keep[j]) {
            if (thread_back(&s->t[j])) { bad++; say("thread %d did not come back", s->t[j].tid); }
            else made++;
        }
    for (j = 0; j < s->nt; j++) if (regs_back(&s->t[j])) bad++;
    for (i = 0; i < nl; i++) sig_of[i] = 0;        /* of a time that is undone */

    switches_back(s);
    /* The renderer last: a texture that comes straight out of the video ring is
     * filled from it again, so the frame has to be back in its slot. */
    if (vid && s->has_vid) video_wait(600, "start again");
    gl->rw_undo_mark = s->id; gl->rw_undo_head = s->gl_head;
    gl->rw_undo_frame = s->gl_frame;
    __sync_synchronize();
    u = ++gl->rw_undo;
    {
        double end = now() + 2500;
        while (gl->rw_undo_ack != u && now() < end) nap(0.3);
        if (gl->rw_undo_ack != u) say("the renderer did not answer - the picture may be off");
        else if (!gl->rw_undo_ok) say("the renderer had no mark %u - the picture may be off", s->id);
    }
    /* Nobody reads the ring now: put its counters where the game thinks they
     * are. padglhost has already set its own side (tail, frame_ack). */
    gl->head = s->gl_head; gl->frame_seq = s->gl_frame; gl->emit_busy = 0;

    while (nring > k + 1) free_snap(ring[--nring]);
    /* THE CLOCK. The game must read the time the snapshot was taken at, less a
     * hair so it never steps back (padglhost's pause errs the same way). */
    sw->paused_ms = s->paused_ms + (unsigned)(now() - s->at) - 1;
    sw->rw_to = s->id;
    sw->rw_back_ms = (unsigned)back;
    __sync_synchronize();
    sw->rw_gen++;
    sw->rw_busy = 0;
    let_go();
    say("back %.1f s in %.0f ms (%.1f MB in %.0f ms, %d map changes, "
        "%d threads ended, %d made)%s", back / 1000, now() - t0, pages / 256.0,
        t2 - t1, nm, ended, made, bad ? " - NOT CLEANLY" : "");
    return bad ? -2 : 0;
}

/* The one closest to ten seconds of play ago; the oldest there is when none is
 * that old. Pressed again at once it goes ten more: the clock went back too. */
static int pick(double p)
{
    int i, best = -1; double bd = 0;
    for (i = 0; i < nring; i++) {
        double age = p - play_ms(ring[i]->at, ring[i]->paused_ms);
        double d = age > back_ms ? age - back_ms : back_ms - age;
        if (age < 1000) continue;
        if (best < 0 || d < bd) { best = i; bd = d; }
    }
    return best;
}

/* ---------------------------------------------------------------- finding */

static void *map_file(const char *name, size_t n)
{
    char p[512]; int fd; struct stat st; void *m;
    snprintf(p, sizeof p, "%s/%s", dumpdir, name);
    fd = open(p, O_RDWR);
    if (fd < 0) return 0;
    if (fstat(fd, &st) || (size_t)st.st_size < n) { close(fd); return 0; }
    m = mmap(0, n, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    close(fd);
    return m == MAP_FAILED ? 0 : m;
}

/* The game of THIS rig: named `game`, and its /dump/padsw is our padsw. */
static int find_game(void)
{
    DIR *d = opendir("/proc"); struct dirent *e; int found = 0;
    char p[600]; struct stat mine, his;
    snprintf(p, sizeof p, "%s/padsw", dumpdir);
    if (!d || stat(p, &mine)) { if (d) closedir(d); return 0; }
    while (!found && (e = readdir(d))) {
        int q = atoi(e->d_name), fd, n; char c[32];
        if (!q) continue;
        snprintf(p, sizeof p, "/proc/%d/comm", q);
        fd = open(p, O_RDONLY);
        n = fd < 0 ? 0 : (int)read(fd, c, sizeof c - 1);
        if (fd >= 0) close(fd);
        c[n > 0 ? n : 0] = 0;
        if (strcmp(c, "game\n")) continue;
        snprintf(p, sizeof p, "/proc/%d/root/dump/padsw", q);
        if (stat(p, &his) || his.st_dev != mine.st_dev || his.st_ino != mine.st_ino)
            continue;
        snprintf(p, sizeof p, "/proc/%d/task", q);
        if (stat(p, &his) || his.st_nlink < 8) continue;   /* a launcher     */
        found = q;
    }
    closedir(d);
    return found;
}

static void forget_game(void)
{
    drop_all();
    nreap = 0; ninfo = 0; nshlist = 0; scratch = 0; sysinsn = 0; fails = 0; off = 0;
    /* A restart makes these files anew (Restart game). */
    if (sw) { sw->rw_on = 0; sw->rw_avail_ms = 0; munmap((void *)sw, PADSW_BYTES); sw = 0; }
    if (gl) { munmap((void *)gl, PADGL_HDR_BYTES); gl = 0; }
    if (vid) { munmap((void *)vid, PADVID_HDR); vid = 0; }
    if (memfd >= 0) close(memfd);
    memfd = -1; pid = 0;
    if (sw) { sw->rw_on = 0; sw->rw_avail_ms = 0; sw->rw_busy = 0; }
}

static double envd(const char *n, double d)
{ const char *v = getenv(n); return v && *v ? atof(v) : d; }

int main(int argc, char **argv)
{
    double next = 0; unsigned seen = 0; int low = 0; u64 frame0 = 0;
    struct sigaction sa;
    if (argc < 2) { fprintf(stderr, "usage: padrewind <dump dir>\n"); return 2; }
    snprintf(dumpdir, sizeof dumpdir, "%s", argv[1]);
    step_ms = envd("PAD_REWIND_STEP_MS", step_ms);
    back_ms = envd("PAD_REWIND_BACK_MS", back_ms);
    depth = (int)envd("PAD_REWIND_DEPTH", depth);
    if (depth < 2) depth = 2;
    if (depth > MAXSNAP - 1) depth = MAXSNAP - 1;
    memset(&sa, 0, sizeof sa);
    sa.sa_handler = on_quit;
    sigaction(SIGTERM, &sa, 0); sigaction(SIGINT, &sa, 0);

    while (!quit) {
        unsigned want;
        double p;
        nap(10);
        if (!sw) {
            sw = map_file("padsw", PADSW_BYTES);
            if (!sw) { nap(500); continue; }
            seen = sw->rw_key + sw->rw_req;
            next_id = sw->rw_snap + 1;                 /* a second daemon     */
        }
        if (!gl) { gl = map_file("padgl", PADGL_HDR_BYTES); if (!gl) { nap(500); continue; } }
        if (!vid) vid = map_file("padvid", PADVID_HDR);
        if (!pid) {
            char f[64];
            /* A press with nothing to go back to is answered, not kept. */
            if (sw->rw_key + sw->rw_req != seen) {
                seen = sw->rw_key + sw->rw_req; sw->rw_none++;
            }
            if (!gl->rw_host || !(pid = find_game())) { nap(490); continue; }
            snprintf(f, sizeof f, "/proc/%d/mem", pid);
            memfd = open(f, O_RDWR);
            if (memfd < 0 || !find_syscall()) {
                say("cannot read the game (%s) - Rewind is off", strerror(errno));
                off = 1;
            }
            frame0 = gl->frame_seq;
            gl->rw_oldest = next_id;
            continue;
        }
        if (kill(pid, 0)) { say("the game has ended"); forget_game(); continue; }

        want = sw->rw_key + sw->rw_req;
        if (want != seen) {
            int k;
            seen = want;                               /* two at once are one */
            if (sw->paused) {
                /* Paused after the mistake: play on from ten seconds ago. */
                double end = now() + 1500;
                sw->pause_req++;
                while (sw->paused && now() < end) nap(2);
            }
            k = off || sw->paused ? -1 : pick(play_ms(now(), sw->paused_ms));
            if (k < 0) { sw->rw_none++; say("nothing to go back to"); continue; }
            k = rewind_to(k);
            if (k == -1) sw->rw_none++;
            if (k == -2) {
                /* The game may still run; a second try from here would not be
                 * a snapshot anybody can vouch for. */
                say("Rewind is off for the rest of this run");
                drop_all(); off = 1;
            }
            next = now() + step_ms;
        }
        p = play_ms(now(), sw->paused_ms);
        sw->rw_avail_ms = nring && p > play_ms(ring[0]->at, ring[0]->paused_ms)
            ? (unsigned)(p - play_ms(ring[0]->at, ring[0]->paused_ms)) : 0;
        sw->rw_on = !off;
        if (off || sw->paused || sw->stop_want || now() < next) continue;
        /* Not while it boots: nobody wants to go back there. */
        if (gl->frame_seq - frame0 < 300) continue;
        {
            long mb = mem_avail_mb(); int r;
            next = now() + step_ms;
            while (nring > 1 && mb < 1500) {
                if (!low) { low = 1; say("memory is low (%ld MB) - keeping less", mb); }
                drop_oldest();
                mb = mem_avail_mb();
            }
            if (mb < 700) { drop_all(); continue; }
            r = take_snapshot();
            if (r == 1) { next = now() + 300; continue; }
            if (r < 0) {
                if (kill(pid, 0)) continue;
                if (++fails >= 5) {
                    say("snapshots keep failing - Rewind is off for this run");
                    drop_all(); off = 1;
                }
            } else fails = 0;
        }
    }
    /* Leave the game as a save state needs to find it: no copies, none waiting
     * to be collected (criu cannot dump a tree it does not own). */
    drop_all();
    if (pid && sysinsn && nreap && !kill(pid, 0) && !(sw && sw->paused)
        && !stop_all()) {
        reap_children();
        let_go();
    }
    forget_game();
    return 0;
}
