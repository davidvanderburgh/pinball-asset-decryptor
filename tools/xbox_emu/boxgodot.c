/* Preloaded into a Godot game that runs in a box (Barrels of Fun, Looney
 * Tunes).  Two jobs:
 *
 * 1. Sound.  Godot's ALSA thread writes while it holds the sound lock, and lets
 *    go of it only when the card says "busy".  The box's pipe never says that: it
 *    makes the writer wait, so the thread took the lock again at once, every time,
 *    and the game's main thread hardly ever got it: the game stood at its first
 *    screen (PAD-2591).  Here the thread waits for room in the pipe
 *    after it has let go.
 *
 * 2. $PADPACK_LOG: on a boot that is to be kept (boxwarm.py), write down where in
 *    its program the game reads.  All its files are in one pack in there, so an
 *    edit of something the boot had not read yet can go into the saved boot.
 *    The log is a file of 64-bit numbers, mapped: [0] 1 = write down, 0 = stop
 *    (boxwarm.py's word), [1] how many there were, then the places themselves.
 *    When more came than fit, [1] says so and the boot is not kept. */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <fcntl.h>
#include <poll.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>

static volatile uint64_t *places;
static uint64_t room;
static dev_t dev;
static ino_t ino;

__attribute__((constructor)) static void start(void)
{
	const char *path = getenv("PADPACK_LOG");
	struct stat st, me;
	int fd;
	void *p;

	if (!path || stat("/proc/self/exe", &me) || (fd = open(path, O_RDWR | O_CLOEXEC)) < 0)
		return;
	if (!fstat(fd, &st) && st.st_size >= 4096 &&
	    (p = mmap(NULL, st.st_size, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0)) != MAP_FAILED) {
		room = st.st_size / 8 - 2;
		dev = me.st_dev;
		ino = me.st_ino;
		places = p;
	}
	close(fd);
}

static void note(FILE *f, int64_t at, int from)
{
	struct stat st;
	uint64_t n;

	if (!places || !places[0] || from != SEEK_SET || !f)
		return;
	if (fstat(fileno(f), &st) || st.st_ino != ino || st.st_dev != dev)
		return;
	n = __atomic_fetch_add(&places[1], 1, __ATOMIC_SEQ_CST);
	if (n < room)
		places[2 + n] = at;
}

#define SEEK(name, type) \
	int name(FILE *f, type at, int from) \
	{ \
		static int (*real)(FILE *, type, int); \
		if (!real) \
			real = (int (*)(FILE *, type, int))dlsym(RTLD_NEXT, #name); \
		note(f, at, from); \
		return real(f, at, from); \
	}
SEEK(fseek, long)
SEEK(fseeko, off_t)
SEEK(fseeko64, off64_t)

/* -- the sound lock ------------------------------------------------------ */
/* the pipe this thread wrote to since it last let go of a lock, plus one */
static __thread int wrote __attribute__((tls_model("initial-exec")));

ssize_t write(int fd, const void *buf, size_t n)
{
	static ssize_t (*real)(int, const void *, size_t);
	struct stat st;

	if (!real)
		real = (ssize_t (*)(int, const void *, size_t))dlsym(RTLD_NEXT, "write");
	if (n >= 64 && !fstat(fd, &st) && S_ISFIFO(st.st_mode))
		wrote = fd + 1;
	return real(fd, buf, n);
}

/* how many locks this thread holds: ALSA has one of its own inside Godot's */
static __thread int held __attribute__((tls_model("initial-exec")));

#define LOCK(name) \
	int name(pthread_mutex_t *m) \
	{ \
		static int (*real)(pthread_mutex_t *); \
		int r; \
		if (!real) \
			real = (int (*)(pthread_mutex_t *))dlsym(RTLD_NEXT, #name); \
		r = real(m); \
		if (!r) \
			held++; \
		return r; \
	}
LOCK(pthread_mutex_lock)
LOCK(pthread_mutex_trylock)

int pthread_mutex_unlock(pthread_mutex_t *m)
{
	static int (*real)(pthread_mutex_t *);
	int r, fd;

	if (!real)
		real = (int (*)(pthread_mutex_t *))dlsym(RTLD_NEXT, "pthread_mutex_unlock");
	r = real(m);
	if (held > 0)
		held--;
	if (wrote && !held) {
		fd = wrote - 1;
		wrote = 0;
		while (!poll(&(struct pollfd){ .fd = fd, .events = POLLOUT }, 1, 1000))
			;
	}
	return r;
}
