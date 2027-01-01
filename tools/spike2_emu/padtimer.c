/* padtimer.c - the game's 60 Hz timer without a new thread for every tick (PAD-2735).
 *
 * LD_PRELOAD in the game, only when it runs under qemu: padtimer.so on the Spike 2 rig, one half of s3thr.so on the
 * Spike 3 rig. Every Spike 2 and Spike 3 game asks for a timer that calls a function of its own (timer_create,
 * SIGEV_THREAD), and the C library starts a new thread for each tick. Linux does not mind. qemu-user builds a whole CPU
 * for each thread and never frees its register descriptions: 27 KB (Spike 2) to 39 KB (Spike 3) a tick, 60 ticks a
 * second, 6 to 8 GB in an hour of play.
 *
 * Such a timer is made here the way the C library makes it: the kernel sends each tick as a signal to one waiting
 * thread, and that one hands it on. Only, it goes to a thread that has finished an earlier tick when there is one. A
 * tick that comes while the one before is still at work gets a thread of its own, as it always did. The timer itself
 * is the kernel's, so timer_settime, timer_gettime and timer_getoverrun need nothing from here. Any other timer, and
 * one whose threads are to have a stack, a priority or a processor of their own, goes to the C library untouched.
 *
 * What a thread used again does not do: run its thread_local destructors between two ticks.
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
#include <string.h>
#include <sys/syscall.h>
#include <time.h>
#include <unistd.h>

/* pthread_atfork, as libc.so has it: the other is in a part that only links in with the C library's own start files */
extern int __register_atfork(void (*)(void), void (*)(void), void (*)(void), void *);

#ifndef sigev_notify_thread_id
#define sigev_notify_thread_id _sigev_un._tid
#endif
#define TICK 32                             /* the signal the C library keeps for its own timers; nobody else's */

struct timer {                              /* kept for good: a tick may still be on its way to a deleted one */
    void (*fn)(union sigval);
    union sigval value;
    timer_t id;
    int live;
    struct timer *next;
};
struct worker {
    struct timer *t;
    int turn;                               /* futex: one more for each tick */
    struct worker *next;
};

static int (*real_create)(clockid_t, struct sigevent *, timer_t *);
static int (*real_delete)(timer_t);
static pthread_mutex_t lock = PTHREAD_MUTEX_INITIALIZER;
static struct timer *timers;
static struct worker *idle;
static int helper;                          /* the waiting thread's number, 0 before there is one */

static void gone(void *w) { free(w); }      /* the game's function called pthread_exit */

static void *worker(void *at)
{
    struct worker *w = at;
    sigset_t held;
    int turn = 0;
    pthread_sigmask(SIG_SETMASK, NULL, &held);              /* (every signal, as in the C library's) */
    for (;;) {
        while (__atomic_load_n(&w->turn, __ATOMIC_ACQUIRE) == turn)
            syscall(SYS_futex, &w->turn, FUTEX_WAIT_PRIVATE, turn, NULL, NULL, 0);
        turn++;
        pthread_sigmask(SIG_SETMASK, &held, NULL);
        pthread_cleanup_push(gone, w);
        w->t->fn(w->t->value);
        pthread_cleanup_pop(0);
        pthread_mutex_lock(&lock);
        w->next = idle; idle = w;
        pthread_mutex_unlock(&lock);
    }
    return NULL;
}

static void tick(struct timer *t)
{
    struct worker *w;
    pthread_attr_t let_go;
    pthread_t id;
    pthread_mutex_lock(&lock);
    if (!t->live) { pthread_mutex_unlock(&lock); return; }
    if ((w = idle)) idle = w->next;
    pthread_mutex_unlock(&lock);
    if (!w) {
        if (!(w = calloc(1, sizeof *w))) return;
        pthread_attr_init(&let_go);
        pthread_attr_setdetachstate(&let_go, PTHREAD_CREATE_DETACHED);
        if (pthread_create(&id, &let_go, worker, w)) { free(w); w = NULL; }
        pthread_attr_destroy(&let_go);
        if (!w) return;
    }
    w->t = t;
    __atomic_add_fetch(&w->turn, 1, __ATOMIC_RELEASE);
    syscall(SYS_futex, &w->turn, FUTEX_WAKE_PRIVATE, 1, NULL, NULL, 0);
}

static void *wait_for_ticks(void *at)
{
    uint64_t want = 1ull << (TICK - 1);     /* (the C library's own calls refuse this signal) */
    siginfo_t si;
    (void)at;
    syscall(SYS_rt_sigprocmask, SIG_BLOCK, &want, NULL, 8);
    __atomic_store_n(&helper, (int)syscall(SYS_gettid), __ATOMIC_RELEASE);
    syscall(SYS_futex, &helper, FUTEX_WAKE_PRIVATE, 1, NULL, NULL, 0);
    for (;;)
        if (syscall(SYS_rt_sigtimedwait, &want, &si, NULL, 8) == TICK && si.si_code == SI_TIMER)
            tick(si.si_value.sival_ptr);
    return NULL;
}

/* a forked child has no timers, and none of these threads */
static void before_fork(void) { pthread_mutex_lock(&lock); }
static void after_fork_parent(void) { pthread_mutex_unlock(&lock); }
static void after_fork_child(void) { pthread_mutex_init(&lock, NULL); idle = NULL; timers = NULL; helper = 0; }

__attribute__((constructor)) static void set_up(void)
{
    if (real_create) return;
    real_delete = (int (*)(timer_t))dlsym(RTLD_NEXT, "timer_delete");
    real_create = (int (*)(clockid_t, struct sigevent *, timer_t *))dlsym(RTLD_NEXT, "timer_create");
    __register_atfork(before_fork, after_fork_parent, after_fork_child, NULL);
}

static int start_helper(void)               /* with the lock held */
{
    pthread_t id;
    sigset_t every, was;
    int e;
    if (helper) return 0;
    sigfillset(&every);                     /* the game's signals go to the game's threads */
    pthread_sigmask(SIG_SETMASK, &every, &was);
    e = pthread_create(&id, NULL, wait_for_ticks, NULL);
    pthread_sigmask(SIG_SETMASK, &was, NULL);
    if (e) return e;
    pthread_detach(id);
    while (!__atomic_load_n(&helper, __ATOMIC_ACQUIRE)) syscall(SYS_futex, &helper, FUTEX_WAIT_PRIVATE, 0, NULL, NULL, 0);
    return 0;
}

static int ordinary(const pthread_attr_t *attr)     /* asks for nothing but "detached", or a smaller stack */
{
    pthread_attr_t usual;
    size_t size = 0, stack = 0;
    void *at = NULL;
    int inherit = PTHREAD_INHERIT_SCHED;
    cpu_set_t cpus;
    if (!attr) return 1;
    if (pthread_getattr_default_np(&usual)) return 0;
    pthread_attr_getstacksize(&usual, &stack);
    pthread_attr_destroy(&usual);
    pthread_attr_getinheritsched(attr, &inherit);
    pthread_attr_getstack(attr, &at, &size);        /* (no stack of its own: the address is 0 - size) */
    return inherit == PTHREAD_INHERIT_SCHED && (uintptr_t)at + size == 0 && size <= stack
        && !pthread_attr_getaffinity_np(attr, sizeof cpus, &cpus) && CPU_COUNT(&cpus) == CPU_SETSIZE;
}

int timer_create(clockid_t clock, struct sigevent *ev, timer_t *id)
{
    struct sigevent to;
    struct timer *t;
    int e;
    set_up();
    if (!ev || ev->sigev_notify != SIGEV_THREAD || !ordinary(ev->sigev_notify_attributes)) return real_create(clock, ev, id);
    if (!(t = calloc(1, sizeof *t))) { errno = EAGAIN; return -1; }
    t->fn = ev->sigev_notify_function;
    t->value = ev->sigev_value;
    t->live = 1;
    pthread_mutex_lock(&lock);
    if ((e = start_helper())) errno = e;
    else {
        memset(&to, 0, sizeof to);
        to.sigev_notify = SIGEV_THREAD_ID;
        to.sigev_signo = TICK;
        to.sigev_value.sival_ptr = t;
        to.sigev_notify_thread_id = helper;
        e = real_create(clock, &to, id);
    }
    if (e) free(t);
    else { t->id = *id; t->next = timers; timers = t; }
    pthread_mutex_unlock(&lock);
    return e ? -1 : 0;
}

int timer_delete(timer_t id)
{
    struct timer *t;
    int e;
    set_up();
    pthread_mutex_lock(&lock);
    if (!(e = real_delete(id)))
        for (t = timers; t; t = t->next) if (t->live && t->id == id) t->live = 0;
    pthread_mutex_unlock(&lock);
    return e;
}
