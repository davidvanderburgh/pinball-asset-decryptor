/* s1_boot.c - the boot menu of a Spike 1 multi-boot card (PAD-2514).
 *
 * A Spike 1 machine's buttons are on its node bus and only a game program drives that, so the menu is not a program of
 * its own: it is this file, linked into a copy of the maker's own program by tools/padvm/s1grow.py. That copy, the
 * menu host, lives in /games/pad_boot beside the versions, and /games/game points at it. It never plays: it brings the
 * boards and the display up as it always does, shows the menu in the display's place, and quits when a version is
 * chosen. The machine's own game_monitor starts /games/game again a second later, and THAT start finds the choice and
 * becomes the chosen version before the program has done anything (pad_start, its entry point).
 *
 *   /games/<first>/                 the first version, as the maker (or the app) made it
 *   /games/pad_boot/game            this host; its other files are links to the first version's
 *   /games/pad_boot/images.conf     the list; /games/pad_boot/first holds the first version's folder name
 *   /games/pad_boot/media/          the menu's sounds, WAV files (PAD-2794)
 *   /games/pad_boot/files/<v>/      another version, whole (identical files are hard links)
 *   /data/pad_boot/last             the version started last
 *   /data/pad_boot/<v>/nv           another version's settings and scores, laid over /data/nv while it runs
 *   /tmp/pad_boot.run               what runs now (memory: gone with the power), so a restart after a crash goes
 *                                   straight back to it, and the next power-up asks again
 *
 * Every failure ends on the first version: no such folder, settings that cannot be laid over, a version that quits
 * again and again. With no list or one version there is no menu at all.
 *
 * System calls only, no C library: pad_start runs before the program's own is up.
 */
#include <stdint.h>
#include "vm_dots.h"
#include "vm_total.h"
#include "vm_words.h"
#include "pb_menu.h"
#include "pb_sound.h"
#include "s1_boot_data.h"            /* PB_SW: the left and right flipper buttons and START, {node, index} */

/* ---- the kernel ---- */
static long sc6(long n, long a, long b, long c, long d, long e, long f)
{
    register long r7 __asm__("r7") = n, r0 __asm__("r0") = a, r1 __asm__("r1") = b, r2 __asm__("r2") = c,
                  r3 __asm__("r3") = d, r4 __asm__("r4") = e, r5 __asm__("r5") = f;
    __asm__ volatile("svc #0" : "+r"(r0) : "r"(r7), "r"(r1), "r"(r2), "r"(r3), "r"(r4), "r"(r5) : "memory", "cc");
    return r0;
}
#define sc5(n, a, b, c, d, e) sc6(n, a, b, c, d, e, 0)
#define SC(n, a, b, c) sc5(n, (long)(a), (long)(b), (long)(c), 0, 0)
enum { N_read = 3, N_write = 4, N_open = 5, N_close = 6, N_unlink = 10, N_execve = 11, N_chdir = 12, N_lseek = 19, N_mount = 21,
       N_sync = 36, N_rename = 38, N_mkdir = 39, N_umount2 = 52, N_fsync = 118, N_mmap2 = 192, N_getdents64 = 217,
       N_exit_group = 248, N_clock_gettime = 263 };
#define O_WR 01101                   /* O_WRONLY | O_CREAT | O_TRUNC */
#define MS_BIND 4096
#define MNT_DETACH 2

void *memset(void *d, int c, unsigned n);
void *memcpy(void *d, const void *s, unsigned n);
void __aeabi_memcpy(void *d, const void *s, unsigned n) { memcpy(d, s, n); }
void __aeabi_memcpy4(void *d, const void *s, unsigned n) { memcpy(d, s, n); }
void __aeabi_memcpy8(void *d, const void *s, unsigned n) { memcpy(d, s, n); }
void __aeabi_memset(void *d, unsigned n, int c) { memset(d, c, n); }
void __aeabi_memset4(void *d, unsigned n, int c) { memset(d, c, n); }
void __aeabi_memset8(void *d, unsigned n, int c) { memset(d, c, n); }
void __aeabi_memclr(void *d, unsigned n) { memset(d, 0, n); }
void __aeabi_memclr4(void *d, unsigned n) { memset(d, 0, n); }
void __aeabi_memclr8(void *d, unsigned n) { memset(d, 0, n); }

#define GAMES "/games/"
#define BOOT "/games/pad_boot/"
#define KEPT "/data/pad_boot"
#define RUN "/tmp/pad_boot.run"
#define NV "/data/nv"
#define NV_MENU "/tmp/pad_boot_nv"
#define QUICK_S 30                   /* a version that quits sooner than this after its start ... */
#define QUICK_N 5                    /* ... this many times in a row gives way to the first one */

static int64_t now_ms(void)
{
    struct { long s, ns; } t = {0, 0};
    SC(N_clock_gettime, 1 /* CLOCK_MONOTONIC */, &t, 0);
    return (int64_t)t.s * 1000 + t.ns / 1000000;
}

/* words joined into a path (up to four, a null ends them); 0 when it does not fit */
#define PATH 200
static int join(char *out, const char *a, const char *b, const char *c, const char *d)
{
    const char *part[4] = {a, b, c, d};
    int n = 0;
    for (int i = 0; i < 4 && part[i]; i++)
        for (const char *s = part[i]; *s; s++) {
            if (n >= PATH - 1) { out[0] = 0; return 0; }
            out[n++] = *s;
        }
    out[n] = 0;
    return 1;
}

static int slurp(const char *path, char *buf, int cap)       /* the file's text, ended by a 0; its length or -1 */
{
    long fd = SC(N_open, path, 0, 0), r;
    int n = 0;
    buf[0] = 0;
    if (fd < 0) return -1;
    while (n < cap - 1 && (r = SC(N_read, fd, buf + n, cap - 1 - n)) > 0) n += (int)r;
    SC(N_close, fd, 0, 0);
    buf[n] = 0;
    return n;
}

static int all_out(long fd, const char *s, int n)
{
    while (n > 0) {
        long r = SC(N_write, fd, s, n);
        if (r <= 0) return 0;
        s += r;
        n -= (int)r;
    }
    return 1;
}

static int len(const char *s) { int n = 0; while (s[n]) n++; return n; }

/* a small file replaced in one move */
static int put(const char *path, const char *text)
{
    char tmp[PATH];
    if (!join(tmp, path, ".new", 0, 0)) return 0;
    long fd = SC(N_open, tmp, O_WR, 0644);
    if (fd < 0) return 0;
    int ok = all_out(fd, text, len(text));
    if (SC(N_fsync, fd, 0, 0) < 0) ok = 0;
    SC(N_close, fd, 0, 0);
    return ok && SC(N_rename, tmp, path, 0) == 0;
}

static void say(const char *a, const char *b, const char *c)
{
    char s[PATH];
    if (join(s, "pad_boot: ", a, b, c)) { all_out(2, s, len(s)); all_out(2, "\n", 1); }
}

/* ---- another version's settings: /data/pad_boot/<v>/nv, a copy of the first version's the first time ---- */
struct dent { uint64_t ino; int64_t off; uint16_t rec; uint8_t type; char name[]; } __attribute__((packed));

static int copy_file(const char *from, const char *to)
{
    static char b[16384];
    long in = SC(N_open, from, 0, 0), out, r = 0;
    if (in < 0) return 0;
    out = SC(N_open, to, O_WR, 0666);
    int ok = out >= 0;
    while (ok && (r = SC(N_read, in, b, sizeof b)) > 0) ok = all_out(out, b, (int)r);
    if (r < 0) ok = 0;
    if (out >= 0) { if (SC(N_fsync, out, 0, 0) < 0) ok = 0; SC(N_close, out, 0, 0); }
    SC(N_close, in, 0, 0);
    return ok;
}

/* the folder's files and folders, as deep as `deep` says (the settings are /data/nv/<title>/<part>/<file>) */
static int copy_tree(const char *from, const char *to, int deep)
{
    char d[1024], a[PATH], b[PATH];
    long fd = SC(N_open, from, 040000 /* O_DIRECTORY on ARM */, 0), n;
    int ok = 1;
    SC(N_mkdir, to, 0777, 0);
    if (fd < 0) return 0;
    while (ok && (n = SC(N_getdents64, fd, d, sizeof d)) > 0)
        for (long at = 0; ok && at < n; ) {
            struct dent *e = (struct dent *)(d + at);
            at += e->rec;
            if (pb_eq(e->name, ".") || pb_eq(e->name, "..")) continue;
            if (!join(a, from, "/", e->name, 0) || !join(b, to, "/", e->name, 0)) ok = 0;
            else {
                long sub = SC(N_open, a, 040000, 0);
                if (sub >= 0) { SC(N_close, sub, 0, 0); if (deep > 0) ok = copy_tree(a, b, deep - 1); }
                else ok = copy_file(a, b);
            }
        }
    SC(N_close, fd, 0, 0);
    return ok;
}

/* `v`'s own settings laid over /data/nv; `copy`: the first time they start as the first version's */
static int own_settings(const char *v, int copy)
{
    char dir[PATH], nv[PATH], part[PATH];
    if (!join(dir, KEPT "/", v, 0, 0) || !join(nv, dir, "/nv", 0, 0) || !join(part, dir, "/nv.new", 0, 0)) return 0;
    SC(N_mkdir, KEPT, 0755, 0);
    SC(N_mkdir, dir, 0755, 0);
    SC(N_mkdir, NV, 0755, 0);
    long fd = SC(N_open, nv, 040000, 0);
    if (fd >= 0) SC(N_close, fd, 0, 0);
    else if (!copy) { if (SC(N_mkdir, nv, 0777, 0) < 0) return 0; }
    else {                                         /* copied beside it, then moved in: half a copy is never used */
        if (!copy_tree(NV, part, 3) || SC(N_rename, part, nv, 0) < 0) return 0;
        SC(N_sync, 0, 0, 0);
    }
    return sc5(N_mount, (long)nv, (long)NV, 0, MS_BIND, 0) == 0;
}

/* ---- the start of the program ---- */
static pb_t menu;
static int menu_on;                  /* this run is the menu's (else the host simply plays: the last resort) */
static char conf[8192], first[PB_SLUG];
static pbs_t sound;

/* The host's settings are a copy in memory of the version's played last, so it comes up as loud as the operator set that
 * one (the volume is a setting of the program's) and cannot touch a version's own. Another title's settings are no use
 * to it: then the first version's. */
static int menu_settings(void)
{
    char last[PB_SLUG], nv[PATH], game[PATH];
    long fd = -1;
    slurp(KEPT "/last", last, sizeof last);
    if (pb_name_ok(last) && join(nv, KEPT "/", last, "/nv", 0) && join(game, nv, "/", first, 0))
        fd = SC(N_open, game, 040000, 0);
    if (fd >= 0) SC(N_close, fd, 0, 0);
    SC(N_mkdir, NV_MENU, 0777, 0);
    sc5(N_mount, (long)"pad_boot", (long)NV_MENU, (long)"tmpfs", 0, 0);
    int ok = copy_tree(fd >= 0 ? nv : NV, NV_MENU, 3) && sc5(N_mount, (long)NV_MENU, (long)NV, 0, MS_BIND, 0) == 0;
    SC(N_umount2, NV_MENU, MNT_DETACH, 0);                                  /* what lies over /data/nv stays */
    return ok;
}

/* the sounds of the list, mapped: read from the card as they play */
static void sounds(int conf_len)
{
    pbs_load(&sound, &menu, conf, conf_len);
    sound.gain = sound.vol * 65536 / 100;          /* the programs play near full scale: the amplifier sets the volume */
    for (int i = 0; i < sound.n; i++) {
        char path[PATH];
        long fd = join(path, BOOT "media/", sound.clip[i].name, 0, 0) ? SC(N_open, path, 0, 0) : -1, size, at;
        if (fd >= 0) {
            size = SC(N_lseek, fd, 0, 2);
            at = size > 0 ? sc6(N_mmap2, 0, size, 1 /* PROT_READ */, 1 /* MAP_SHARED */, fd, 0) : -1;
            SC(N_close, fd, 0, 0);
            if ((unsigned long)at < 0xfffff000ul && pbs_wav(&sound.clip[i], (const uint8_t *)at, (uint32_t)size)) continue;
        }
        say("no sound from ", sound.clip[i].name, 0);
    }
}

/* the version's program in this one's place; comes back only when that failed */
static void become(int i, char **envp)
{
    char dir[PATH], prog[PATH];
    char *argv[2] = {prog, 0};
    if (!(i ? join(dir, BOOT "files/", menu.slug[i], 0, 0) : join(dir, GAMES, first, 0, 0))) return;
    if (!join(prog, dir, "/game", 0, 0)) return;
    if (SC(N_chdir, dir, 0, 0) < 0) { say("no folder ", dir, 0); return; }
    if (i && !own_settings(menu.slug[i], 1)) { say("no settings for ", menu.slug[i], 0); return; }
    say("starting ", prog, 0);
    SC(N_execve, prog, argv, envp);
    say("could not start ", prog, 0);
}

static void plain_nv(void) { for (int i = 0; i < 8 && SC(N_umount2, NV, MNT_DETACH, 0) == 0; i++) ; }

static void mark(int i, int quick, int64_t now)              /* "<version> <quick restarts> <seconds>" */
{
    char s[PB_SLUG + 32], num[16];
    int n = len(menu.slug[i]), k = 0;
    long t = (long)(now / 1000);
    memcpy(s, menu.slug[i], (unsigned)n);
    s[n++] = ' ';
    s[n++] = (char)('0' + (quick > 9 ? 9 : quick));
    s[n++] = ' ';
    do num[k++] = (char)('0' + t % 10); while ((t /= 10) && k < 15);
    while (k) s[n++] = num[--k];
    s[n] = 0;
    put(RUN, s);
}

/* called with the kernel's own stack (argc, argv, 0, envp, 0) before anything of the program has run */
__attribute__((used)) void pad_entry(long *sp)
{
    char run[PB_SLUG + 40];
    char **envp = (char **)(sp + 1 + sp[0] + 1);
    int64_t now = now_ms();
    plain_nv();
    int n = slurp(BOOT "images.conf", conf, sizeof conf), conf_len = n < 0 ? 0 : n;
    pb_load(&menu, conf, conf_len);
    n = slurp(BOOT "first", first, sizeof first);
    while (n > 0 && first[n - 1] <= ' ') first[--n] = 0;
    if (!pb_name_ok(first)) { say("no first version named", 0, 0); return; }
    if (menu.n < 2) { become(0, envp); return; }
    n = slurp(RUN, run, sizeof run);
    if (n > 0) {
        int a = 0, i, quick = 0, since = 0;
        while (run[a] && run[a] != ' ') a++;
        if (run[a]) {
            run[a] = 0;
            quick = pb_int(run, a + 1, n, 0);
            for (a++; run[a] && run[a] != ' '; ) a++;
            since = pb_int(run, a, n, 0);
        }
        i = pb_find(&menu, run);
        if (i >= 0) {
            int s = (int)(now / 1000) - since;
            quick = s >= 0 && s < QUICK_S ? quick + 1 : 0;
            if (i && quick > QUICK_N) {
                say(menu.slug[i], " keeps quitting: the first version instead", 0);
                i = quick = 0;
                put(KEPT "/last", menu.slug[0]);
            }
            mark(i, quick, now);
            become(i, envp);
            if (i) {
                plain_nv();
                mark(0, 0, now);
                become(0, envp);
            }
            SC(N_unlink, RUN, 0, 0);
            return;                                /* not even the first: the host plays */
        }
    }
    SC(N_mkdir, KEPT, 0755, 0);
    if (!menu_settings()) own_settings("menu", 0);                          /* it must not touch a version's */
    sounds(conf_len);
    menu_on = 1;
    say("the menu", 0, 0);
}

__asm__(".text\n.arm\n.global pad_start\n.type pad_start, %function\npad_start:\n"
        "  mov r6, r0\n  mov r7, sp\n  mov r0, sp\n  bic sp, sp, #7\n  bl pad_entry\n"
        "  mov sp, r7\n  mov r0, r6\n  mov r1, #0\n  mov r2, #0\n  ldr pc, =_start\n  .ltorg\n");

/* ---- the menu, in the display thread; the buttons, on the node bus's ---- */
static const struct { int node, idx; } SW[3] = PB_SW;
static volatile unsigned pressed[3];
static volatile unsigned heard;                    /* the nodes whose switches are being read, */
static unsigned char told[32];                     /* over and over: the program asks once, then waits seconds */
static unsigned char down[3];

extern void g_inputs(unsigned char node, const unsigned char *b) __asm__("_Z42sys_node_board_device_switch_update_inputshPKh");
extern int g_write(int fd, const void *b, unsigned n) __asm__("write");
extern int g_transfer(const unsigned char *tx, unsigned char *rx) __asm__("_Z23NODEBUS_TransferMessagePKhPh");

void pad_update_inputs(unsigned char node, const unsigned char *b)
{
    unsigned char copy[8];
    if (!menu_on) { g_inputs(node, b); return; }
    memcpy(copy, b, 8);
    for (int k = 0; k < 3; k++)
        if (SW[k].node == node) {
            unsigned bit = 1u << (SW[k].idx & 7);
            int on = !(b[SW[k].idx >> 3] & bit);
            if (on && !down[k] && heard >> node & 1) pressed[k]++;      /* held since power-up is not a press */
            down[k] = (unsigned char)on;
            copy[SW[k].idx >> 3] |= (unsigned char)bit;                 /* the host never sees them */
        }
    if (node < 32 && told[node] < 3 && ++told[node] == 3) heard |= 1u << node;
    g_inputs(node, copy);
}

/* no coil fires while the menu is up: the request is answered as if it had been sent */
int pad_transfer(const unsigned char *tx, unsigned char *rx)
{
    if (menu_on && tx && (tx[0] & 0x80) && tx[1] > 1 && tx[2] == 0x40) {
        unsigned back = tx[tx[1] + 2];
        if (back > 2 && rx) memset(rx, 0, back - 2);
        return 1;
    }
    return g_transfer(tx, rx);
}

/* what the program's sound thread sends to the amplifier: 16-bit stereo, 44100 a second. Its own sounds are not heard
 * while the menu is up. */
int pad_i2s_write(int fd, const void *buf, unsigned n)
{
    static int16_t out[2048];
    if (!menu_on || n > sizeof out || (n & 3)) return g_write(fd, buf, n);
    pbs_mix(&sound, out, (int)(n / 4), 44100);
    return g_write(fd, out, n);
}

static void choose(int i)
{
    SC(N_mkdir, KEPT, 0755, 0);
    put(KEPT "/last", menu.slug[i]);
    mark(i, 0, now_ms() - QUICK_S * 1000);
    say("chosen: ", menu.slug[i], 0);
    SC(N_sync, 0, 0, 0);
    SC(N_exit_group, 0, 0, 0);
}

int pad_panel_write(int fd, const void *buf, unsigned n)
{
    static uint8_t sh[VMD_W * VMD_H], out[4096];
    static unsigned taken[3];
    static int64_t t0;
    static int open, was, picked = -1;
    static unsigned moves;
    if (!menu_on || n < 2048 || n > sizeof out) return g_write(fd, buf, n);
    int64_t now = now_ms();
    if (!t0) t0 = now;
    int ready = 1;
    for (int k = 0; k < 3; k++) if (!(heard >> SW[k].node & 1)) ready = 0;
    if (!open || (open == 1 && !ready && now - t0 < 30000)) {           /* the countdown waits for the buttons */
        char last[PB_SLUG];
        slurp(KEPT "/last", last, sizeof last);
        if (!open) say("the menu is up", 0, 0);
        pb_open(&menu, last, now);
        open = 1;
        menu.wait = 1;
        was = menu.sel;
    } else if (open == 1) { open = 2; menu.wait = 0; say(ready ? "the buttons answer" : "no buttons yet: counting down", 0, 0); }
    for (int k = 0; k < 3; k++)
        while (taken[k] != pressed[k]) { taken[k]++; pb_press(&menu, k, now); }
    int i = pb_step(&menu, now);
    if (i >= 0) picked = i;
    if (menu.sel != was) { was = menu.sel; moves++; }
    pbs_show(&sound, menu.sel, moves, picked >= 0);
    if (picked >= 0 && pbs_done(&sound, now)) choose(picked);               /* once its sound has played out */
    pb_draw(&menu, sh, now);
    memcpy(out, buf, n);
    memset(out, 0, 2048);                                               /* 4 bit-planes of 128 x 32 */
    for (int d = 0; d < VMD_W * VMD_H; d++)
        for (int p = 0; p < 4; p++)
            if (sh[d] >> p & 1) out[p * 512 + (d >> 3)] |= (uint8_t)(0x80 >> (d & 7));
    return g_write(fd, out, n);
}
