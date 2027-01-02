/* soundturn.c - lets a game go on while its sound waits (PAD-2803). Loaded in a game that a video is made of (clock.sh).
 *
 * The game's sound then goes into a small pipe that is emptied as fast as the game runs, so its sound thread waits in
 * write() nearly all the time. Godot's holds the sound lock there, and takes it again the moment it has let go of it:
 * the game's main thread, which asks for the same lock, never got a turn, and the game stood still at its start or drew
 * next to nothing. Here a thread that had to wait in write() rests a moment each time it lets go of a lock after it.
 */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <sys/syscall.h>
#include <sys/types.h>
#include <time.h>
#include <unistd.h>

__asm__(".symver dlsym,dlsym@GLIBC_2.2.5");

#define WAITED_NS 500000L       /* a write this long had to wait */
#define REST_NS 100000L
#define LOCKS 4                 /* ALSA's own are let go of before the game's */

static __thread int rests;
static ssize_t (*real_write)(int, const void *, size_t);
static int (*real_unlock)(void *);

/* the real time and a real wait: past the replay's clock (padspeed.c) */
static long now(void)
{
    struct timespec t;
    syscall(SYS_clock_gettime, CLOCK_MONOTONIC, &t);
    return t.tv_sec * 1000000000L + t.tv_nsec;
}

ssize_t write(int fd, const void *buf, size_t n)
{
    long t = now();
    ssize_t r;
    if (!real_write) real_write = (ssize_t (*)(int, const void *, size_t))dlsym(RTLD_NEXT, "write");
    r = real_write(fd, buf, n);
    if (r > 0) {
        int e = errno;
        if (now() - t > WAITED_NS) rests = LOCKS;
        errno = e;
    }
    return r;
}

int pthread_mutex_unlock(void *m)
{
    int r;
    if (!real_unlock) real_unlock = (int (*)(void *))dlsym(RTLD_NEXT, "pthread_mutex_unlock");
    r = real_unlock(m);
    if (rests > 0) {
        struct timespec t = { 0, REST_NS };
        int e = errno;
        rests--;
        syscall(SYS_nanosleep, &t, 0);
        errno = e;
    }
    return r;
}
