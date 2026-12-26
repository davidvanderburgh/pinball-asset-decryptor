/* cgc_buttons.c - PAD-2513: remote buttons on a Chicago Gaming remake (Medieval Madness, Attack from Mars, Monster Bash
 * and Cactus Canyon 1.13), a library of its own the game's start script preloads.
 *
 * The same contract as Stern's (resources/remote/pad-buttons.c, PAD-1467).  The app writes one line to CTL,
 * "<mask hex> <deadline cs> <door bit> <door open>"; until the deadline (uptime in centiseconds, never more than 3 s
 * ahead) the game sees those buttons pressed, and only while the machine's REAL coin door is open.  Twice a second STATE
 * says the game is running with this library: "<uptime cs> <16 hex>", 8 bytes of which two are used:
 *
 *   byte 0  bits 4 to 7: Back, Minus, Plus, Enter as the real buttons are (a 0 is a pressed one)
 *   byte 1  bit 0: the coin door, 1 when it is open
 *
 * Both files are in /dev, which these systems keep in memory (/run is on the board's own storage on some of them).  If
 * /dev is not in memory nothing is written and no button works.
 *
 *   MM, AFM, MB   Exec6809 runs the pinball ROM for a slice of time.  The board exchange has filled the ROM's switch
 *                 bytes just before; the buttons are byte 0x19 of `emuio`, a 1 is a pressed one.
 *   CC 1.13       z5_gpio_xfer reads the cabinet's switches: two bytes, a 0 is a closed contact.  The program's own
 *                 tables say which bit is which button.
 *
 * Each of those is hooked at its first instructions, which are looked at first: a program whose functions do not start
 * the way this knows (or that has no symbols: Pulp Fiction) is left alone.  The preload line also reaches the start
 * script's own nice and sleep: there the library does nothing.
 *
 * Built once by build_buttons.py; the app ships cgc_buttons.so.  Tests and the emulator point PAD_BUTTONS_DIR at a folder
 * of their own. */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <elf.h>
#include <fcntl.h>
#include <pthread.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/resource.h>
#include <sys/syscall.h>
#include <sys/vfs.h>
#include <time.h>
#include <unistd.h>

#define BUTTONS     0xf0u       /* the four service buttons, in the mask and in the ROM's switch byte alike */
#define DOOR_BIT    8u
#define DOOR_SWITCH 22          /* the coin door's switch in all four games' matrix, closed while the door is shut */
#define AHEAD_CS    300u
#define POLL_MS     20

static char ctl_path[96], state_path[96], log_path[96];

static uint32_t now_cs(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (uint32_t)t.tv_sec * 100u + (uint32_t)(t.tv_nsec / 10000000L);
}

static void say(const char *what)
{
    FILE *f = fopen(log_path, "ae");
    if (!f) return;
    fprintf(f, "[%u] remote buttons: %s\n", now_cs(), what);
    fclose(f);
}

/* ---- the program's file ---------------------------------------------------------------------------------------- */
static uint8_t *exe;
static size_t exe_size;

static int exe_map(void)
{
    int fd = open("/proc/self/exe", O_RDONLY | O_CLOEXEC);
    off_t n;
    if (fd < 0) return 0;
    n = lseek(fd, 0, SEEK_END);
    if (n > (off_t)sizeof(Elf32_Ehdr)) {
        exe = mmap(NULL, (size_t)n, PROT_READ, MAP_PRIVATE, fd, 0);
        exe_size = (size_t)n;
        if (exe == MAP_FAILED) exe = NULL;
    }
    close(fd);
    return exe && !memcmp(exe, ELFMAG, SELFMAG) && exe[EI_CLASS] == ELFCLASS32;
}

/* a symbol of the program (none is position independent: the value is the address; bit 0 is Thumb) */
static uint32_t exe_sym(const char *want)
{
    const Elf32_Ehdr *eh = (const Elf32_Ehdr *)exe;
    const Elf32_Shdr *sh = (const Elf32_Shdr *)(exe + eh->e_shoff);
    if (eh->e_type != ET_EXEC || !eh->e_shoff || eh->e_shoff + (size_t)eh->e_shnum * sizeof *sh > exe_size) return 0;
    for (int i = 0; i < eh->e_shnum; i++) {
        if (sh[i].sh_type != SHT_SYMTAB || sh[i].sh_link >= eh->e_shnum
            || (size_t)sh[i].sh_offset + sh[i].sh_size > exe_size) continue;
        const Elf32_Sym *s = (const Elf32_Sym *)(exe + sh[i].sh_offset);
        const Elf32_Shdr *st = &sh[sh[i].sh_link];
        if ((size_t)st->sh_offset + st->sh_size > exe_size) continue;
        const char *str = (const char *)(exe + st->sh_offset);
        for (unsigned k = 0; k < sh[i].sh_size / sizeof *s; k++)
            if (s[k].st_value && s[k].st_name < st->sh_size && !strcmp(str + s[k].st_name, want)) return s[k].st_value;
    }
    return 0;
}

/* ---- hooking a function at its first instructions --------------------------------------------------------------- */
static uint16_t *tramp;         /* one page: the moved instructions of each hooked function */

/* Where a function already hooked by somebody else (the emulator's shim) jumps to, or 0. */
static uint32_t jumps_to(uint32_t fn)
{
    const uint8_t *p = (const uint8_t *)(uintptr_t)(fn & ~1u);
    uint32_t to;
    if (fn & 1) {
        static const uint8_t nop[2] = {0x00, 0xbf}, jump[4] = {0xdf, 0xf8, 0x00, 0xf0};     /* ldr.w pc, [pc] */
        if (((uintptr_t)p & 2) && !memcmp(p, nop, 2)) p += 2;
        if (((uintptr_t)p & 2) || memcmp(p, jump, 4)) return 0;
    } else {
        static const uint8_t jump[4] = {0x04, 0xf0, 0x1f, 0xe5};                            /* ldr pc, [pc, #-4] */
        if (memcmp(p, jump, 4)) return 0;
    }
    memcpy(&to, p + 4, 4);
    return to;
}

/* Puts a jump to *to* over the start of the Thumb function *fn* and returns how to call the original: its first
 * instructions, moved, then the rest of it.  0, and nothing changed, when they are not ones known to be movable. */
static uint32_t hook(uint32_t fn, void *to)
{
    uint32_t there = jumps_to(fn), at = fn & ~1u, dest = (uint32_t)(uintptr_t)to, pool[4];
    uint16_t *src = (uint16_t *)(uintptr_t)at, *out;
    int need = (at & 2) ? 5 : 4, in = 0, n = 0, lits = 0, fix[4];
    long pg = sysconf(_SC_PAGESIZE);
    uintptr_t base = at & ~(uintptr_t)(pg - 1);
    if (!there) {
        if (!(fn & 1)) return 0;
        if (!tramp) {
            tramp = mmap(NULL, (size_t)pg, PROT_READ | PROT_WRITE | PROT_EXEC, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
            if (tramp == MAP_FAILED) { tramp = NULL; return 0; }
        }
        out = tramp;
        while (in < need) {
            uint16_t w = src[in];
            if (w == 0xe92d) {                                              /* push.w {...} */
                out[n++] = w; out[n++] = src[in + 1];
                in += 2;
            } else if ((w & 0xfe00) == 0xb400 || (w & 0xff80) == 0xb080     /* push {...}; sub sp, #n */
                       || (w & 0xf800) == 0x2000 || (w & 0xff00) == 0x4600) {   /* movs rd, #n; mov rd, rm */
                if ((w & 0xff00) == 0x4600 && ((w & 0x87) == 0x87 || (w & 0x78) == 0x78)) return 0;     /* of pc */
                out[n++] = w;
                in++;
            } else if ((w & 0xf800) == 0x4800 && lits < 4) {                /* ldr rt, [pc, #n]: the same value */
                uint32_t lit = ((at + (uint32_t)in * 2 + 4) & ~3u) + (w & 0xffu) * 4;
                memcpy(&pool[lits], (const void *)(uintptr_t)lit, 4);
                fix[lits++] = n;
                out[n++] = 0xf8df; out[n++] = (uint16_t)((w >> 8 & 7) << 12);
                in++;
            } else return 0;
        }
        if (n & 1) out[n++] = 0xbf00;
        there = (at + (uint32_t)in * 2) | 1;
        out[n++] = 0xf8df; out[n++] = 0xf000;                               /* ldr.w pc, [pc]: on with the rest */
        memcpy(out + n, &there, 4);
        n += 2;
        for (int i = 0; i < lits; i++, n += 2) {
            uint32_t pc = ((uint32_t)(uintptr_t)(out + fix[i]) + 4) & ~3u;
            memcpy(out + n, &pool[i], 4);
            out[fix[i] + 1] |= (uint16_t)((uint32_t)(uintptr_t)(out + n) - pc);
        }
        __builtin___clear_cache((char *)out, (char *)(out + n));
        there = (uint32_t)(uintptr_t)out | 1;
    }
    if (mprotect((void *)base, (size_t)pg * 2, PROT_READ | PROT_WRITE | PROT_EXEC)
        && mprotect((void *)base, (size_t)pg, PROT_READ | PROT_WRITE | PROT_EXEC)) return 0;
    if (fn & 1) {
        uint16_t *p = src;
        if (at & 2) *p++ = 0xbf00;
        p[0] = 0xf8df; p[1] = 0xf000;
        memcpy(p + 2, &dest, 4);
    } else {
        uint32_t w = 0xe51ff004;
        memcpy(src, &w, 4);
        memcpy(src + 2, &dest, 4);
    }
    if (mprotect((void *)base, (size_t)pg * 2, PROT_READ | PROT_EXEC)) mprotect((void *)base, (size_t)pg, PROT_READ | PROT_EXEC);
    __builtin___clear_cache((char *)src, (char *)src + 12);
    return there;
}

/* ---- what is asked for, and what the machine's own switches say -------------------------------------------------- */
static volatile uint32_t want_mask, want_until;     /* the thread writes, the game's hook reads */
static volatile uint32_t looks, real_buttons;       /* the hook writes, the thread reads */
static volatile int door_open;

/* the buttons to press now */
static uint32_t pressed_now(void)
{
    uint32_t m = want_mask;
    return m && door_open && (int32_t)(want_until - now_cs()) >= 0 ? m : 0;
}

/* MM, AFM, MB */
static volatile uint8_t *rom_buttons;
static int (*pf_switch)(int);
static int (*exec_real)(int, int, int, int);
static uint8_t added;           /* what this library pressed: the board exchange need not rewrite the byte each time */

static int exec_hook(int a, int b, int c, int d)
{
    uint8_t now, m;
    if (added) *rom_buttons &= (uint8_t)~added;
    added = 0;
    now = *rom_buttons;
    real_buttons = now & BUTTONS;
    door_open = pf_switch(DOOR_SWITCH) == 0;
    m = (uint8_t)(pressed_now() & ~now);
    if (m) { *rom_buttons = now | m; added = m; }
    looks++;
    return exec_real(a, b, c, d);
}

/* CC 1.13: the switch entries are 196 bytes each at g_z5io: +0x2e flags, +0x38 how the game reads it */
#define Z5_ENTRY(c)   (z5io + (c) * 196)
#define Z5_ENTRIES    0x61
static volatile uint8_t *z5io;
static const volatile int32_t *z5_map;      /* a WPC switch number (D1 to D8: 1 to 8; 11 to 88: 9 to 72) -> its entry */
static void (*xfer_real)(uint8_t *, uint8_t *);

static void xfer_hook(uint8_t *in, uint8_t *out)
{
    uint32_t real = 0, m;
    int door = z5_map[(DOOR_SWITCH / 10 - 1) * 8 + DOOR_SWITCH % 10 - 1 + 9], entry[4];
    xfer_real(in, out);
    if (z5_map[0xf0] != -1 || door < 0 || door >= Z5_ENTRIES) return;       /* the tables are made at power-up */
    for (int i = 0; i < 4; i++) {
        entry[i] = z5_map[5 + i];
        if (entry[i] < 0 || entry[i] > 15) return;
        /* flag 0x10: the contact reads the other way around */
        if (!(in[entry[i] >> 3] >> (entry[i] & 7) & 1) ^ !!(Z5_ENTRY(entry[i])[0x2e] & 0x10)) real |= 0x10u << i;
    }
    real_buttons = real;
    door_open = *(const volatile int32_t *)(Z5_ENTRY(door) + 0x38) == 0;
    m = pressed_now();
    for (int i = 0; i < 4; i++) {
        uint8_t bit = (uint8_t)(1u << (entry[i] & 7));
        if (!(m & (0x10u << i))) continue;
        if (Z5_ENTRY(entry[i])[0x2e] & 0x10) in[entry[i] >> 3] |= bit;
        else in[entry[i] >> 3] &= (uint8_t)~bit;
    }
    looks++;
}

/* ---- the thread: the two files ----------------------------------------------------------------------------------- */
/* the next number of the line, or 0 when there is none (sscanf would need a newer C library than the machine's) */
static int number(const char **at, unsigned base, uint32_t *v)
{
    const char *p = *at;
    int n = 0;
    while (*p == ' ') p++;
    for (*v = 0; n < 10; p++, n++) {
        unsigned d = *p >= '0' && *p <= '9' ? (unsigned)(*p - '0') : *p >= 'a' && *p <= 'f' ? (unsigned)(*p - 'a') + 10 : 99;
        if (d >= base) break;
        *v = *v * base + d;
    }
    *at = p;
    return n > 0;
}

static void read_ctl(void)
{
    char line[64];
    const char *p = line;
    uint32_t mask, until, bit, open_is;
    uint32_t cs = now_cs();
    int fd = open(ctl_path, O_RDONLY | O_CLOEXEC);
    ssize_t n = fd < 0 ? 0 : read(fd, line, sizeof line - 1);
    if (fd >= 0) close(fd);
    line[n > 0 ? n : 0] = 0;
    /* a line of this machine's kind only: a mask of the four buttons, the door's own bit, held 3 s at most */
    if (!number(&p, 16, &mask) || !number(&p, 10, &until) || !number(&p, 10, &bit) || !number(&p, 10, &open_is) || !mask
        || (mask & ~BUTTONS) || bit != DOOR_BIT
        || open_is != 1 || until < cs || until - cs > AHEAD_CS) { want_mask = 0; return; }
    want_until = until;
    want_mask = mask;
}

static void *watch(void *arg)
{
    uint32_t seen = 0, at = 0, cs;
    (void)arg;
    /* the game runs at the highest priority and what it starts inherits that */
    setpriority(PRIO_PROCESS, (id_t)syscall(SYS_gettid), -5);
    for (;; usleep(POLL_MS * 1000)) {
        read_ctl();
        cs = now_cs();
        if (cs - at < 50 || looks == seen) continue;        /* a game that no longer looks at its switches says nothing */
        char line[48];
        int n = snprintf(line, sizeof line, "%u %02x%02x000000000000\n", cs, ~real_buttons & 0xffu, door_open ? 1 : 0);
        int fd = open(state_path, O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0644);
        if (fd >= 0) { if (write(fd, line, (size_t)n) != n) { } close(fd); }
        at = cs;
        seen = looks;
    }
    return NULL;
}

/* ---- the install: after every library's own start (the emulator's shim hooks in its), before the game's --------- */
static int in_memory(const char *dir)
{
    struct statfs s;
    return statfs(dir, &s) == 0 && ((uint32_t)s.f_type == 0x01021994u || (uint32_t)s.f_type == 0x858458f6u);
}

static void install(void)
{
    const char *dir = getenv("PAD_BUTTONS_DIR");
    uint32_t fn, a, b;
    pthread_t th;
    sigset_t all, old;
    int ok = 0;
    if (!exe_map()) return;
    if ((fn = exe_sym("Exec6809")) && (a = exe_sym("emuio")) && (b = exe_sym("emu_getPF_Sw"))) ok = 1;
    else if ((fn = exe_sym("z5_gpio_xfer")) && (a = exe_sym("g_z5io")) && (b = exe_sym("z5_sw_wms_to_cgc_map"))) ok = 2;
    munmap(exe, exe_size);
    exe = NULL;
    if (!ok) return;
    if (!dir || !*dir) {
        dir = "/dev";
        if (!in_memory(dir)) return;
    }
    snprintf(ctl_path, sizeof ctl_path, "%s/pad-buttons", dir);
    snprintf(state_path, sizeof state_path, "%s/pad-buttons.state", dir);
    snprintf(log_path, sizeof log_path, "%s/pad-buttons.log", dir);
    if (ok == 1) {
        rom_buttons = (volatile uint8_t *)(uintptr_t)(a + 0x19);
        pf_switch = (int (*)(int))(uintptr_t)b;
        /* the original has to be known before the hook can run: nothing of the game does yet */
        exec_real = (int (*)(int, int, int, int))(uintptr_t)hook(fn, (void *)exec_hook);
        ok = exec_real != NULL;
    } else {
        z5io = (volatile uint8_t *)(uintptr_t)a;
        z5_map = (const volatile int32_t *)(uintptr_t)b;
        xfer_real = (void (*)(uint8_t *, uint8_t *))(uintptr_t)hook(fn, (void *)xfer_hook);
        ok = xfer_real != NULL;
    }
    if (!ok) { say("this program does not start the way this library knows, so it is left alone"); return; }
    sigfillset(&all);                   /* the game's signals stay the game's threads' */
    pthread_sigmask(SIG_SETMASK, &all, &old);
    if (pthread_create(&th, NULL, watch, NULL) == 0) { pthread_detach(th); say("on"); }
    else say("FAIL - no thread");
    pthread_sigmask(SIG_SETMASK, &old, NULL);
}

typedef int (*start_fn)(int (*)(int, char **, char **), int, char **, void (*)(void), void (*)(void), void (*)(void), void *);

__attribute__((visibility("default")))
int __libc_start_main(int (*main_fn)(int, char **, char **), int argc, char **argv, void (*init)(void),
                      void (*fini)(void), void (*rtld_fini)(void), void *stack_end)
{
    start_fn next = (start_fn)(uintptr_t)dlsym(RTLD_NEXT, "__libc_start_main");
    if (!next) _exit(127);
    install();
    return next(main_fn, argc, argv, init, fini, rtld_fini, stack_end);
}
