/* Preloaded into criu 4.1: newer kernels refuse SO_PASSCRED / SO_PASSSEC on
 * anything but unix and netlink sockets, and criu asks every socket.
 *
 * PADFIX_SIZES="<file number>:<size>,...": say these files are that long.  A
 * Godot game's program can get new pictures and sounds at its end after the
 * game was saved (boxwarm.py); criu would refuse it for its length alone. */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/stat.h>

#ifndef SO_PASSSEC
#define SO_PASSSEC 34
#endif

static int not_ours(int fd, int level, int name)
{
	int dom = 0;
	socklen_t n = sizeof(dom);
	static int (*real)(int, int, int, void *, socklen_t *);

	if (level != SOL_SOCKET || (name != SO_PASSCRED && name != SO_PASSSEC))
		return 0;
	if (!real)
		real = dlsym(RTLD_NEXT, "getsockopt");
	return !real(fd, SOL_SOCKET, SO_DOMAIN, &dom, &n) && dom != AF_UNIX && dom != AF_NETLINK;
}

int getsockopt(int fd, int level, int name, void *val, socklen_t *len)
{
	static int (*real)(int, int, int, void *, socklen_t *);

	if (not_ours(fd, level, name)) {
		memset(val, 0, *len);
		return 0;
	}
	if (!real)
		real = dlsym(RTLD_NEXT, "getsockopt");
	return real(fd, level, name, val, len);
}

int setsockopt(int fd, int level, int name, const void *val, socklen_t len)
{
	static int (*real)(int, int, int, const void *, socklen_t);

	if (not_ours(fd, level, name))
		return 0;
	if (!real)
		real = dlsym(RTLD_NEXT, "setsockopt");
	return real(fd, level, name, val, len);
}

/* (strtoull would tie this to a newer glibc) */
static unsigned long long number(const char *p, const char **end)
{
	unsigned long long n = 0;

	for (; *p >= '0' && *p <= '9'; p++)
		n = n * 10 + (unsigned long long)(*p - '0');
	*end = p;
	return n;
}

int fstat64(int fd, struct stat64 *st)
{
	static int (*real)(int, struct stat64 *);
	const char *p = getenv("PADFIX_SIZES");
	int rc;

	if (!real)
		real = dlsym(RTLD_NEXT, "fstat64");
	rc = real(fd, st);
	while (rc == 0 && p && *p) {
		const char *e;
		unsigned long long ino = number(p, &e), size;

		if (*e != ':')
			break;
		size = number(e + 1, &e);
		if (ino == st->st_ino && (unsigned long long)st->st_size > size)
			st->st_size = size;
		p = *e == ',' ? e + 1 : e;
	}
	return rc;
}
