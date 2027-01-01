/* PAD-2735: a timer through tools/spike2_emu/padtimer.c (preloaded) does what the C library's does.
 * Prints "ticks N threads M" and "ok" when every check holds. */
#define _GNU_SOURCE
#include <assert.h>
#include <pthread.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

static int tids[20000], ntid, ticks, busy, most, others;
static pthread_mutex_t m = PTHREAD_MUTEX_INITIALIZER;
static void on(union sigval v)
{
    int i, t = gettid();
    sigset_t s;
    assert(v.sival_int == 1234);
    pthread_sigmask(SIG_SETMASK, NULL, &s);
    assert(sigismember(&s, SIGUSR1));       /* held while a tick runs */
    sigdelset(&s, SIGUSR1);
    pthread_sigmask(SIG_SETMASK, &s, NULL);
    pthread_mutex_lock(&m);
    for (i = 0; i < ntid && tids[i] != t; i++) ;
    if (i == ntid) tids[ntid++] = t;
    ticks++;
    pthread_mutex_unlock(&m);
}
static void slow(union sigval v)
{
    int b = __atomic_add_fetch(&busy, 1, __ATOMIC_SEQ_CST);
    (void)v;
    if (b > most) most = b;
    usleep(30000);
    __atomic_sub_fetch(&busy, 1, __ATOMIC_SEQ_CST);
}
static void leaves(union sigval v) { (void)v; __atomic_add_fetch(&others, 1, __ATOMIC_SEQ_CST); pthread_exit(NULL); }
static volatile sig_atomic_t signals;
static void got(int s) { (void)s; signals++; }

static timer_t start(void (*fn)(union sigval), int ms, pthread_attr_t *attr)
{
    struct sigevent ev;
    struct itimerspec every = { { 0, ms * 1000000L }, { 0, ms * 1000000L } }, left;
    timer_t t;
    memset(&ev, 0, sizeof ev);
    ev.sigev_notify = fn ? SIGEV_THREAD : SIGEV_SIGNAL;
    ev.sigev_signo = SIGUSR2;
    ev.sigev_value.sival_int = 1234;
    if (fn) { ev.sigev_notify_function = fn; ev.sigev_notify_attributes = attr; }
    assert(!timer_create(CLOCK_MONOTONIC, &ev, &t) && !timer_settime(t, 0, &every, NULL));
    assert(!timer_gettime(t, &left) && left.it_interval.tv_nsec == ms * 1000000L && timer_getoverrun(t) >= 0);
    return t;
}
static void upto(int *n, int want) { while (__atomic_load_n(n, __ATOMIC_SEQ_CST) < want) usleep(1000); }

int main(int argc, char **argv)
{
    int want = argc > 1 ? atoi(argv[1]) : 300, now, k, st;
    pthread_attr_t let_go;
    timer_t t;
    alarm(60);
    pthread_attr_init(&let_go);
    pthread_attr_setdetachstate(&let_go, PTHREAD_CREATE_DETACHED);
    t = start(on, 2, NULL);
    upto(&ticks, want);
    assert(!timer_delete(t));
    usleep(50000);
    now = ticks;
    usleep(50000);
    assert(now == ticks);                   /* deleted: no more of it */
    printf("ticks %d threads %d\n", ticks, ntid);
    fflush(stdout);
    if (argc > 2) return 0;
    t = start(on, 2, &let_go); upto(&ticks, now + 50); timer_delete(t);
    t = start(slow, 5, NULL); usleep(300000); timer_delete(t);
    assert(most > 1);                       /* a tick does not wait for a slow one before it */
    t = start(leaves, 2, NULL); upto(&others, 30); timer_delete(t);
    signal(SIGUSR2, got);
    t = start(NULL, 2, NULL); while (signals < 20) usleep(1000); timer_delete(t);
    usleep(200000);
    if (!(k = fork())) {                    /* a child starts afresh */
        alarm(10);
        now = ticks;
        start(on, 2, NULL);
        upto(&ticks, now + 30);
        _exit(0);
    }
    assert(waitpid(k, &st, 0) == k && !st);
    puts("ok");
    return 0;
}
