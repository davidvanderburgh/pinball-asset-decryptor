/* s3thr.c - a game that starts a new thread for every picture reuses finished ones (PAD-2735).
 *
 * LD_PRELOAD in the game (with ../spike2_emu/padtimer.c, one s3thr.so), only when it runs under qemu. On some screens a Spike 3 game's
 * picture thread starts a helper thread a video frame. Linux does not mind. qemu-user builds a whole CPU for each
 * thread and never frees its register descriptions: 39 KB a thread, over 1 MB a second. (padtimer.c: the same from the
 * game's 60 Hz timer, all the time.)
 *
 * So a thread that has started CHURN others gets its next ones from here: a thread whose work is done waits for the
 * next piece of work instead of ending. To the game it is what it was: the id pthread_create gives back is that of
 * the thread the work really runs on, no two live pieces of work share one, and join and detach behave the same. A
 * game's ordinary threads (a few dozen, started once) never come here, nor does one that asks for a stack, a priority
 * or a processor of its own.
 *
 * What a reused thread does not do: run its thread_local destructors between two pieces of work.
 */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <linux/futex.h>
#include <pthread.h>
#include <sched.h>
#include <signal.h>
#include <stdint.h>
#include <stdlib.h>
#include <sys/prctl.h>
#include <sys/syscall.h>
#include <unistd.h>

#define CHURN 64

enum { RUNNING, DONE, ENDED };              /* ENDED: the work called pthread_exit, the thread itself is going */
struct worker {
    pthread_t id;
    void *(*fn)(void *);
    void *arg, *ret;
    int turn;                               /* futex: one more for each piece of work */
    int state;                              /* futex: a join waits for it to leave RUNNING */
    int detached;
    sigset_t mask;                          /* a new thread has its starter's signal mask and name */
    char name[16];
    struct worker *next_idle, *next;
};

static int (*real_create)(pthread_t *, const pthread_attr_t *, void *(*)(void *), void *);
static int (*real_join)(pthread_t, void **);
static int (*real_detach)(pthread_t);
static pthread_mutex_t lock = PTHREAD_MUTEX_INITIALIZER;
static struct worker *idle, *all;
static __thread unsigned started;

static void wait_while(int *at, int is)
{
    while (__atomic_load_n(at, __ATOMIC_ACQUIRE) == is) syscall(SYS_futex, at, FUTEX_WAIT_PRIVATE, is, NULL, NULL, 0);
}

static void wake(int *at) { syscall(SYS_futex, at, FUTEX_WAKE_PRIVATE, 0x7fffffff, NULL, NULL, 0); }

/* after a fork only the forking thread is there: none of the waiting ones */
static void before_fork(void) { pthread_mutex_lock(&lock); }
static void after_fork_parent(void) { pthread_mutex_unlock(&lock); }
static void after_fork_child(void) { pthread_mutex_init(&lock, NULL); idle = all = NULL; }

__attribute__((constructor)) static void set_up(void)
{
    if (real_create) return;
    real_join = (int (*)(pthread_t, void **))dlsym(RTLD_NEXT, "pthread_join");
    real_detach = (int (*)(pthread_t))dlsym(RTLD_NEXT, "pthread_detach");
    real_create = (int (*)(pthread_t *, const pthread_attr_t *, void *(*)(void *), void *))dlsym(RTLD_NEXT, "pthread_create");
    pthread_atfork(before_fork, after_fork_parent, after_fork_child);
}

static struct worker *find(pthread_t t)     /* with the lock held */
{
    struct worker *w = all;
    while (w && !pthread_equal(w->id, t)) w = w->next;
    return w;
}

static void forget(struct worker *w)        /* with the lock held */
{
    struct worker **p = &all;
    while (*p != w) p = &(*p)->next;
    *p = w->next;
    free(w);
}

static void ended(void *at)                 /* the work called pthread_exit: this thread is really ending */
{
    struct worker *w = at;
    pthread_mutex_lock(&lock);
    if (w->detached) { real_detach(w->id); forget(w); pthread_mutex_unlock(&lock); return; }
    __atomic_store_n(&w->state, ENDED, __ATOMIC_RELEASE);
    wake(&w->state);                        /* (under the lock: a join frees w) */
    pthread_mutex_unlock(&lock);
}

static void *worker(void *at)
{
    struct worker *w = at;
    int turn = 0;
    for (;;) {
        void *ret;
        wait_while(&w->turn, turn);
        turn = __atomic_load_n(&w->turn, __ATOMIC_ACQUIRE);
        prctl(PR_SET_NAME, w->name);
        pthread_sigmask(SIG_SETMASK, &w->mask, NULL);
        pthread_cleanup_push(ended, w);
        ret = w->fn(w->arg);
        pthread_cleanup_pop(0);
        pthread_mutex_lock(&lock);
        w->ret = ret;
        __atomic_store_n(&w->state, DONE, __ATOMIC_RELEASE);
        if (w->detached) { w->next_idle = idle; idle = w; }
        pthread_mutex_unlock(&lock);
        wake(&w->state);                    /* (w is only freed by its own thread's end: still there) */
    }
    return NULL;
}

/* Attributes that ask for nothing a waiting thread is not already: at most "detached", or a smaller stack. */
static int ordinary(const pthread_attr_t *attr, int *detached)
{
    static size_t stack;
    pthread_attr_t usual;
    size_t size = 0;
    void *at = NULL;
    int d = 0, inherit = PTHREAD_INHERIT_SCHED;
    cpu_set_t cpus;
    *detached = 0;
    if (!attr) return 1;
    if (!stack) {
        if (pthread_getattr_default_np(&usual)) return 0;
        pthread_attr_getstacksize(&usual, &stack);
        pthread_attr_destroy(&usual);
    }
    pthread_attr_getdetachstate(attr, &d);
    pthread_attr_getinheritsched(attr, &inherit);
    pthread_attr_getstack(attr, &at, &size);            /* (no stack of its own: the address is 0 - size) */
    if (inherit != PTHREAD_INHERIT_SCHED || (uintptr_t)at + size != 0 || size > stack) return 0;
    if (pthread_attr_getaffinity_np(attr, sizeof cpus, &cpus) || CPU_COUNT(&cpus) != CPU_SETSIZE) return 0;
    *detached = d == PTHREAD_CREATE_DETACHED;
    return 1;
}

int pthread_create(pthread_t *t, const pthread_attr_t *attr, void *(*fn)(void *), void *arg)
{
    struct worker *w;
    int e = 0, usual, detached;
    set_up();
    usual = ordinary(attr, &detached);
    if (!usual || started < CHURN) {
        e = real_create(t, attr, fn, arg);
        if (!e && usual) started++;
        return e;
    }
    pthread_mutex_lock(&lock);
    if ((w = idle)) idle = w->next_idle;
    else if (!(w = calloc(1, sizeof *w))) e = EAGAIN;
    else if ((e = real_create(&w->id, NULL, worker, w))) free(w);
    else { w->next = all; all = w; }
    if (!e) {
        w->fn = fn; w->arg = arg; w->detached = detached; w->state = RUNNING;
        pthread_sigmask(SIG_SETMASK, NULL, &w->mask);
        prctl(PR_GET_NAME, w->name);
        *t = w->id;
        __atomic_add_fetch(&w->turn, 1, __ATOMIC_RELEASE);
        wake(&w->turn);
    }
    pthread_mutex_unlock(&lock);
    return e;
}

int pthread_join(pthread_t t, void **ret)
{
    struct worker *w;
    int e = 0;
    set_up();
    if (pthread_equal(t, pthread_self())) return real_join(t, ret);      /* (its own answer: EDEADLK) */
    pthread_mutex_lock(&lock);
    w = find(t);
    if (w && w->detached) { pthread_mutex_unlock(&lock); return EINVAL; }
    pthread_mutex_unlock(&lock);
    if (!w) return real_join(t, ret);
    wait_while(&w->state, RUNNING);
    pthread_mutex_lock(&lock);
    if (w->state == ENDED) {
        forget(w);
        pthread_mutex_unlock(&lock);
        return real_join(t, ret);
    }
    if (ret) *ret = w->ret;
    w->detached = 1;                        /* until it is used again there is nothing to join */
    w->next_idle = idle; idle = w;
    pthread_mutex_unlock(&lock);
    return e;
}

int pthread_detach(pthread_t t)
{
    struct worker *w;
    int e = 0;
    set_up();
    pthread_mutex_lock(&lock);
    w = find(t);
    if (!w) e = real_detach(t);
    else if (w->detached) e = EINVAL;
    else if (w->state == ENDED) { forget(w); e = real_detach(t); }
    else {
        w->detached = 1;
        if (w->state == DONE) { w->next_idle = idle; idle = w; }
    }
    pthread_mutex_unlock(&lock);
    return e;
}
