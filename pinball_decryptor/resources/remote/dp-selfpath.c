/* PAD-2157: The Big Lebowski's game program (start.game), loaded before it.
 *
 * Its PyInstaller 2 loader reads its own path with readlink("/proc/self/exe") into a stack buffer it never
 * cleared and never ends the result with a 0: whatever the stack held after the path becomes part of the name,
 * and the program can't open itself ("Cannot open self ...").  Its stock name, start, happens to land on a clean
 * stack; renamed start.game (PAD's remote access puts a small start in its place) it often doesn't.  This ends
 * every readlink result with a 0 when there is room for it, which is what the loader assumed.
 *
 * Build (x86-64, old glibc symbols only):
 *   gcc -shared -fPIC -O2 -fno-stack-protector -nostartfiles -o dp-selfpath.so dp-selfpath.c
 */
#define _GNU_SOURCE
#include <errno.h>
#include <sys/syscall.h>
#include <unistd.h>

ssize_t readlink(const char *path, char *buf, size_t size)
{
    long n = syscall(SYS_readlink, path, buf, size);
    if (n >= 0 && (size_t)n < size)
        buf[n] = 0;
    return n;
}
