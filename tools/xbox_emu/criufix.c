/* Preloaded into criu 4.1: newer kernels refuse SO_PASSCRED / SO_PASSSEC on
 * anything but unix and netlink sockets, and criu asks every socket. */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <string.h>
#include <sys/socket.h>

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
