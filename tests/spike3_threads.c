/* PAD-2735: threads through tools/spike3_emu/s3thr.c (preloaded) behave as threads do, and few are really made.
 * Prints "real N" (how many kernel threads did the work) when every check holds. */
#define _GNU_SOURCE
#include <assert.h>
#include <pthread.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/wait.h>
#include <unistd.h>

static int tids[100000], ntid, finished;
static pthread_mutex_t m = PTHREAD_MUTEX_INITIALIZER;
static void seen(void)
{
    int i, t = gettid();
    pthread_mutex_lock(&m);
    for (i = 0; i < ntid && tids[i] != t; i++) ;
    if (i == ntid) tids[ntid++] = t;
    pthread_mutex_unlock(&m);
}
static pthread_t self_of[8];
static pthread_barrier_t bar;
static void *twice(void *a) { seen(); return (void *)((long)a * 2); }
static void *leaves(void *a) { seen(); pthread_exit((void *)((long)a * 3)); }
static void *together(void *a) { seen(); self_of[(long)a] = pthread_self(); pthread_barrier_wait(&bar); return a; }
static void *alone(void *a) { seen(); if (a) pthread_detach(pthread_self()); __atomic_add_fetch(&finished, 1, __ATOMIC_SEQ_CST); return NULL; }
static void *named(void *a)
{
    char n[16]; sigset_t s;
    pthread_getname_np(pthread_self(), n, sizeof n);
    pthread_sigmask(SIG_SETMASK, NULL, &s);
    assert(!strcmp(n, "starter") && !sigismember(&s, SIGUSR1));
    sigaddset(&s, SIGUSR1); pthread_sigmask(SIG_SETMASK, &s, NULL);
    pthread_setname_np(pthread_self(), "other");
    return a;
}

static char own[1 << 18] __attribute__((aligned(65536)));
static void *where(void *a) { return __builtin_frame_address(0); }

int main(int argc, char **argv)
{
    pthread_t t[8];
    void *r;
    pthread_attr_t at;
    long i, k, rounds = argc > 1 ? atol(argv[1]) : 2000;
    pthread_setname_np(pthread_self(), "starter");
    for (i = 0; i < rounds; i++) {
        assert(!pthread_create(&t[0], NULL, twice, (void *)i) && !pthread_join(t[0], &r) && (long)r == 2 * i);
    }
    if (argc > 2) { printf("real %d\n", ntid); return 0; }
    for (i = 0; i < 200; i++) {                         /* eight at a time: eight different ids, each its own */
        pthread_barrier_init(&bar, NULL, 8);
        for (k = 0; k < 8; k++) assert(!pthread_create(&t[k], NULL, together, (void *)k));
        for (k = 7; k >= 0; k--) assert(!pthread_join(t[k], &r) && (long)r == k && pthread_equal(t[k], self_of[k]));
        for (k = 0; k < 8; k++) for (int j = 0; j < k; j++) assert(!pthread_equal(t[j], t[k]));
    }
    for (i = 0; i < 300; i++) assert(!pthread_create(&t[0], NULL, named, NULL) && !pthread_join(t[0], NULL));
    for (i = 0; i < 300; i++) {                         /* let go by the starter, or by itself */
        assert(!pthread_create(&t[0], NULL, alone, (void *)(i & 1)));
        if (!(i & 1)) assert(!pthread_detach(t[0]));
        if (i % 20 == 0) usleep(2000);
    }
    pthread_attr_init(&at);                             /* started already let go, as the games do it */
    pthread_attr_setdetachstate(&at, PTHREAD_CREATE_DETACHED);
    for (i = 0; i < 300; i++) { assert(!pthread_create(&t[0], &at, alone, NULL)); if (i % 20 == 0) usleep(2000); }
    while (__atomic_load_n(&finished, __ATOMIC_SEQ_CST) < 600) usleep(1000);
    usleep(20000);
    printf("real %d\n", ntid);
    for (i = 0; i < 50; i++)                            /* work that ends its own thread */
        assert(!pthread_create(&t[0], NULL, leaves, (void *)i) && !pthread_join(t[0], &r) && (long)r == 3 * i);
    for (i = 0; i < 50; i++) { assert(!pthread_create(&t[0], NULL, leaves, NULL)); pthread_detach(t[0]); }
    fflush(stdout);
    usleep(200000);                                     /* (qemu itself hangs a fork made while threads are ending) */
    if (!(k = fork())) {                                /* a child has none of the waiting threads */
        alarm(10);
        for (i = 0; i < 100; i++) assert(!pthread_create(&t[0], NULL, twice, (void *)i) && !pthread_join(t[0], &r) && (long)r == 2 * i);
        _exit(0);
    }
    assert(waitpid(k, (int *)&i, 0) == k && !(int)i);
    for (i = 0; i < 100; i++) assert(!pthread_create(&t[0], NULL, twice, (void *)i) && !pthread_join(t[0], &r) && (long)r == 2 * i);
    pthread_attr_setdetachstate(&at, PTHREAD_CREATE_JOINABLE);
    pthread_attr_setstack(&at, own, sizeof own);        /* a stack of its own is honoured */
    assert(!pthread_create(&t[0], &at, where, NULL) && !pthread_join(t[0], &r));
    assert((char *)r >= own && (char *)r < own + sizeof own);
    puts("ok");
    return 0;
}
