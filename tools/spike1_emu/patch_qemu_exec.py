"""patch_qemu_exec.py <qemu source> - the container's build of the Spike 1 emulator only (PAD-2592).

On Windows the kernel hands every ARM program to the patched qemu (binfmt).  That table is the engine's whole Linux
VM's, so on a Mac it is left alone: changing it would change what the Spike 2 and Chicago Gaming containers run on.
There the game's shell and its programs are started through /.padqemu/game (emu_root.sh, S1_QEMU_SELF=1), and with
this patch whatever they start runs through it too: an ARM program, or a script whose interpreter is one.
"""
import sys

OLD = """    ret = is_execveat
        ? safe_execveat(dirfd, exe, argp, envp, flags)
        : safe_execve(exe, argp, envp);
"""
NEW = """    char s1_buf[256];
    char **s1_argp = is_execveat ? NULL : s1_self_argv(exe, argp, argc, s1_buf);
    if (s1_argp) {
        ret = safe_execve(s1_argp[0], s1_argp, envp);
        g_free(s1_argp);
    } else
    ret = is_execveat
        ? safe_execveat(dirfd, exe, argp, envp, flags)
        : safe_execve(exe, argp, envp);
"""
ANCHOR = "static int do_execv(CPUArchState *cpu_env, int dirfd,\n"
HELPER = r"""/* PAD/spike1: start an ARM program through this emulator itself, with no
 * help from the kernel (patch_qemu_exec.py). */
#define S1_SELF "/.padqemu/game"      /* the rig finds the game by this name */
#define S1_SELF_ARM "/.padqemu/arm"   /* everything else it starts */
static const char *s1_self(const char *exe)
{
    const char *base = strrchr(exe, '/');
    base = base ? base + 1 : exe;
    return !strcmp(base, "game") || !strcmp(base, "gamer")
        ? S1_SELF : S1_SELF_ARM;
}

static ssize_t s1_head(const char *path, char *buf, size_t n)
{
    ssize_t got;
    int fd = open(path, O_RDONLY | O_CLOEXEC);
    if (fd < 0) {
        return -1;
    }
    got = read(fd, buf, n);
    close(fd);
    return got;
}

static bool s1_is_arm(const char *h, ssize_t n)
{
    return n >= 20 && !memcmp(h, "\177ELF\1\1", 6) && h[18] == 40 && !h[19];
}

/* The argument list that runs exe, or NULL to leave it to the kernel (which
 * also names the error of a file that is not there).  buf is 256 bytes and
 * holds the interpreter's name while the list is in use. */
static char **s1_self_argv(const char *exe, char **argp, int argc, char *buf)
{
    char head[20], *interp = NULL, *arg = NULL, *end;
    char **out;
    ssize_t n;
    int i, k = 0;

    if (access(S1_SELF, X_OK) || access(S1_SELF_ARM, X_OK) || access(exe, X_OK)) {
        return NULL;
    }
    n = s1_head(exe, buf, 255);
    if (n > 2 && buf[0] == '#' && buf[1] == '!') {
        buf[n] = 0;
        end = strchr(buf, '\n');
        if (!end) {
            return NULL;
        }
        *end = 0;
        g_strchomp(buf + 2);
        interp = g_strchug(buf + 2);
        arg = strpbrk(interp, " \t");
        if (arg) {
            *arg++ = 0;
            arg = g_strchug(arg);
        }
        n = s1_head(interp, head, sizeof(head));
        if (!s1_is_arm(head, n)) {
            return NULL;
        }
    } else if (!s1_is_arm(buf, n)) {
        return NULL;
    }
    out = g_new0(char *, argc + 7);
    out[k++] = (char *)(interp ? S1_SELF_ARM : s1_self(exe));
    out[k++] = (char *)"-0";
    out[k++] = interp ? interp : argc ? argp[0] : (char *)exe;
    if (interp) {
        out[k++] = interp;
        if (arg && *arg) {
            out[k++] = arg;
        }
    }
    out[k++] = (char *)exe;
    for (i = 1; i < argc; i++) {
        out[k++] = argp[i];
    }
    return out;
}

"""


def main():
    path = sys.argv[1] + "/linux-user/syscall.c"
    with open(path, encoding="utf-8", newline="") as f:
        src = f.read()
    if "s1_self_argv" in src:
        print("already patched")
        return 0
    if src.count(OLD) != 1 or src.count(ANCHOR) != 1:
        print("EXEC PATCH TARGET NOT FOUND (qemu version drift?)", file=sys.stderr)
        return 1
    src = src.replace(OLD, NEW).replace(ANCHOR, HELPER + ANCHOR)
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(src)
    print("patched: ARM programs start through the emulator itself")
    return 0


if __name__ == "__main__":
    sys.exit(main())
