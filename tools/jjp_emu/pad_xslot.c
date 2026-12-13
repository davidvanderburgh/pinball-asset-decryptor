/* pad_xslot.c - a JJP rig slot's game sees DISPLAY=:1, and draws on the slot's
 * own X server (PAD-2071).
 *
 * The JJP game puts hardware error H0027 ("Terminal services detected") on the
 * screen on any display but :0 or :1 (PAD-1318), and rig 0 already has :1.  A
 * rig slot's X server therefore runs on its own number (:111 for rig 1, :121
 * for rig 2), the game is still told DISPLAY=:1, and this library, in the
 * slot jail's /etc/ld.so.preload, turns a connect() to X display 0 or 1 into a
 * connect to the slot's pair: display 1 -> N, display 0 -> N-1, where N is the
 * number in /etc/pad_xslot (run_game.sh writes it).
 *
 * A slot whose game runs in a network namespace of its own (beside its own
 * licence daemons, dongle.sh) cannot reach an abstract socket outside it.
 * Then the file says "<N> net" and display 0 or 1 goes to the socket FILE
 * /tmp/.padx/X0 or X1 instead, which run_game.sh's socat carries to N-1 or N.
 *
 * Both spellings of the X socket are rewritten: the abstract one
 * ("\0/tmp/.X11-unix/X1", which libxcb tries first, and the only one an Xvfb in
 * PAD-Runtime can make) and the file one.  Everything else passes through.
 *
 * Built like pad_nosync.c: no libc symbols but __errno_location (GLIBC_2.2.5,
 * in every x86-64 glibc), raw system calls for the rest, so the one .so loads
 * in any title's jail whatever its glibc.  Without /etc/pad_xslot it does
 * nothing at all.
 */
typedef unsigned long size_t;
typedef unsigned int socklen_t;

extern int *__errno_location(void);

#define SYS_read    0
#define SYS_open    2
#define SYS_close   3
#define SYS_connect 42
#define AF_UNIX     1

static long sys3(long n, long a, long b, long c)
{
    long r;
    __asm__ volatile ("syscall" : "=a"(r) : "a"(n), "D"(a), "S"(b), "d"(c)
                      : "rcx", "r11", "memory");
    return r;
}

static int g_target = -2;          /* -2 not read yet, -1 none */
static int g_file = 0;             /* "net": X goes to /tmp/.padx/X<d> */

static int target(void)
{
    char buf[16];
    long fd, n, i;
    int v = 0, any = 0;
    if (g_target != -2)
        return g_target;
    g_target = -1;
    fd = sys3(SYS_open, (long)"/etc/pad_xslot", 0, 0);
    if (fd < 0)
        return g_target;
    n = sys3(SYS_read, fd, (long)buf, sizeof(buf));
    sys3(SYS_close, fd, 0, 0);
    for (i = 0; i < n && buf[i] >= '0' && buf[i] <= '9'; i++) {
        v = v * 10 + (buf[i] - '0');
        any = 1;
    }
    {
        long j = i;
        while (j < n && buf[j] == ' ')
            j++;
        if (j < n && buf[j] == 'n')
            g_file = 1;
    }
    if (any && v >= 1 && v < 10000)
        g_target = v;
    return g_target;
}

static const char XDIR[] = "/tmp/.X11-unix/X";

int connect(int fd, const void *addr, socklen_t len)
{
    const unsigned char *a = addr;
    unsigned char out[2 + 108];
    long r;
    int t, abs, off, i, n, num;
    socklen_t plen;

    if (!addr || len < 3 || len > sizeof(out) || a[0] != AF_UNIX || a[1] != 0
        || (t = target()) < 0)
        goto pass;
    abs = (a[2] == 0);                         /* abstract: a leading NUL */
    off = 2 + abs;
    for (i = 0; XDIR[i]; i++)
        if (off + i >= (int)len || a[off + i] != (unsigned char)XDIR[i])
            goto pass;
    /* the display number: to len (abstract) or to the NUL (file) */
    n = off + i;
    num = 0;
    plen = len;
    for (i = n; i < (int)len && a[i]; i++) {
        if (a[i] < '0' || a[i] > '9' || i - n > 4)
            goto pass;
        num = num * 10 + (a[i] - '0');
    }
    if (i == n || num > 1 || n + 9 > (int)sizeof(out))
        goto pass;
    if (g_file) {                              /* "\0/tmp/.X11-unix/X1" -> "/tmp/.padx/X1" */
        static const char FDIR[] = "/tmp/.padx/X";
        out[0] = a[0];
        out[1] = a[1];
        for (i = 0; FDIR[i]; i++)
            out[2 + i] = (unsigned char)FDIR[i];
        out[2 + i] = (unsigned char)('0' + num);
        out[3 + i] = 0;
        addr = out;
        len = (socklen_t)(4 + i);
        goto pass;
    }
    num = t - 1 + num;                         /* 1 -> t, 0 -> t-1 */

    for (i = 0; i < n; i++)
        out[i] = a[i];
    {
        char d[8];
        int k = 0;
        do { d[k++] = (char)('0' + num % 10); num /= 10; } while (num && k < 8);
        while (k)
            out[n++] = (unsigned char)d[--k];
    }
    if (abs) {
        plen = (socklen_t)n;                   /* no NUL in an abstract name */
    } else {
        out[n] = 0;
        plen = (socklen_t)(n + 1);
    }
    addr = out;
    len = plen;
pass:
    r = sys3(SYS_connect, fd, (long)addr, len);
    if (r < 0) {
        *__errno_location() = (int)-r;
        return -1;
    }
    return (int)r;
}
