/* cgc_house.c - PAD-2815: house rules on a Chicago Gaming machine (Medieval Madness, Attack from Mars, Monster Bash,
 * Cactus Canyon 1.13 and Pulp Fiction 1.0.2), a library of its own the game's start script preloads.
 *
 * These games keep their settings in a memory chip they read once at boot and write themselves, so nothing outside the
 * game can change one.  The app asks for a change in ASK, and the game makes it itself: on its own main thread, between
 * two turns of its loop (where it sleeps), with its own code, and only while no game is on.
 *
 *   ASK     "<number> <name>=<value> ... end": a request.  A new number is a new request; one without its "end" is not.
 *   STATE   about once a second: "pad-house 1 <uptime cs> <idle> <number> <result>", then a line for each setting,
 *           "<name> <value> <lowest> <highest>".  <number> and <result> are the last request's.
 *           result: 1 done; 2 a game is on; 3 not understood, or a value the game does not take; 4 it did not hold.
 *
 * Both files are in /dev, which these systems keep in memory; if it is not, nothing is written and nothing is changed.
 *
 *   MM, AFM, MB   the pinball ROM's settings are two-byte numbers in its memory with a checksum behind them.  The
 *                 program sends a changed byte to the chip with sam_fram.  Nothing is changed unless the checksum is
 *                 right first.  A new volume also goes to the sound board, as the ROM sends it.
 *   CC 1.13       z5_adj_set, and set_volume for the sound.
 *   PF 1.0.2      no symbols: the functions its own menu sets a setting and the volume with, whose first bytes are
 *                 looked at first.
 *
 * A program this does not know is left alone.  Built once by build_house.py; the app ships cgc_house.so.  Tests and the
 * emulator point PAD_HOUSE_DIR at a folder of their own. */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <elf.h>
#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <sys/vfs.h>
#include <time.h>
#include <unistd.h>

enum { BALLS, EXTRA_BALLS, BALL_SAVE, TILT, VOLUME, FREE_PLAY, COMPETITION, KINDS };
static const char *const NAME[KINDS] = { "balls", "extra_balls", "ball_save", "tilt_warnings", "volume", "free_play",
                                         "competition" };
enum { DONE = 1, IN_GAME, NOT_UNDERSTOOD, NOT_HELD };

#define LOOK_CS     10u         /* how often the loop looks for a request, and */
#define TELL_CS     100u        /* ... says how the game stands */
#define FIRST_CS    500u        /* not before the game has run its loop this long */
#define SETTLE_CS   150u        /* a change is looked at again this long after it was made */

static char ask_path[96], state_path[96], temp_path[104];

/* ---- the games -------------------------------------------------------------------------------------------------- */
struct game {
    int (*ready)(void);                     /* the settings can be read and changed now */
    int (*idle)(void);                      /* no game is on */
    int (*get)(int kind);                   /* -1: this game has no such setting */
    void (*set)(int kind, int value);
    int (*limits)(int kind, int *low, int *high);
};
static const struct game *game;

/* MM, AFM and MB */
struct wpc {
    const char *rom;
    uint16_t from, to, over, at[KINDS];     /* the settings' block (its checksum is at *to*), the attract flag */
    uint16_t volume;                        /* one byte, and a checksum of its own behind it */
};
static const struct wpc WPC[] = {
    { "appdata/rom/mm_10.rom",   0x1B8B, 0x1CAB, 0x87, { 0x1B8B, 0x1B8F, 0x1C3D, 0x1B8D, 0, 0x1C09, 0x1BBD }, 0x1D5D },
    { "afmdata/rom/mars1_1.rom", 0x1B79, 0x1C7B, 0x87, { 0x1B79, 0x1B7D, 0x1C2F, 0x1B7B, 0, 0x1BF7, 0x1BAB }, 0x1D24 },
    { "mbdata/rom/mb_106b.bin",  0x1B1F, 0x1C2B, 0x8D, { 0x1B1F, 0x1B23, 0x1BD3, 0x1B21, 0, 0x1B9F, 0x1B51 }, 0x1CCF },
};
static const int WPC_LIMITS[KINDS][2] = { {1, 10}, {0, 10}, {3, 15}, {1, 10}, {0, 31}, {0, 1}, {0, 1} };
static const struct wpc *wpc;
static uint8_t *ram;
static void (*to_chip)(int addr, int byte);
static void (*to_sound)(int byte);          /* what the ROM writes to its sound board; the program plays the board */

static int wpc_sum(void)
{
    unsigned s = 0;
    for (int a = wpc->from; a < wpc->to; a++) s += ram[a];
    return (int)(~s & 0xffffu);
}
static int word(int a) { return ram[a] << 8 | ram[a + 1]; }
static int volume_sum(void) { return ~ram[wpc->volume] & 0xffff; }
static int wpc_ready(void)
{
    return word(wpc->to) == wpc_sum() && word(wpc->volume + 1) == volume_sum();
}
static int wpc_idle(void) { return ram[wpc->over] == 1; }
static int wpc_get(int k) { return k == VOLUME ? ram[wpc->volume] : word(wpc->at[k]); }
static void wpc_put(int a, int v)
{
    ram[a] = (uint8_t)(v >> 8);
    ram[a + 1] = (uint8_t)v;
    to_chip(a, v >> 8 & 0xff);
    to_chip(a + 1, v & 0xff);
}
static void wpc_set(int k, int v)
{
    if (k == VOLUME) {
        ram[wpc->volume] = (uint8_t)v;
        to_chip(wpc->volume, v);
        wpc_put(wpc->volume + 1, volume_sum());
        if (to_sound) {                     /* the ROM's own volume command, so it is heard at once */
            int c = v * 8 + 7;
            to_sound(0x55);
            to_sound(0xaa);
            to_sound(c);
            to_sound(~c & 0xff);
        }
        return;
    }
    wpc_put(wpc->at[k], v);
    wpc_put(wpc->to, wpc_sum());
}
static int wpc_limits(int k, int *low, int *high)
{
    *low = WPC_LIMITS[k][0];
    *high = WPC_LIMITS[k][1];
    return 1;
}
static const struct game WPC_GAME = { wpc_ready, wpc_idle, wpc_get, wpc_set, wpc_limits };

/* CC 1.13 */
static const uint16_t CC_AT[KINDS] = { 129, 131, 3, 130, 0, 193, 154 };
#define CC_TABLE    0x1db0                  /* the settings' records in `z5` */
#define CC_RECORD   552                     /* one setting's record: its lowest value at +8, its highest at +12 */
#define CC_VOLUME   0x16c                   /* in the chip's game area */
#define CC_OVER     (0x11c + 1)
static const uint8_t *cc_adj;
static const volatile uint8_t *cc_sys;
static uint32_t (*cc_nvram)(int, int);
static uint32_t (*cc_adj_get)(int);
static void (*cc_adj_set)(int, int), (*cc_set_volume)(int), (*cc_sound_volume)(int);

static int cc_ready(void) { return 1; }
static int cc_idle(void)
{
    int n = (int)(cc_nvram(0x44, 1) & 0xff);
    return !(n >= 1 && n <= 4) || cc_sys[CC_OVER];
}
static int cc_get(int k)
{
    return k == VOLUME ? (int)(cc_nvram(CC_VOLUME, 1) & 0xff) : (int)(cc_adj_get(CC_AT[k]) & 0xffff);
}
static void cc_set(int k, int v)
{
    if (k == VOLUME) { cc_set_volume(v); cc_sound_volume(v); }
    else cc_adj_set(CC_AT[k], v);
}
static int cc_limits(int k, int *low, int *high)
{
    *low = 0;
    *high = 31;
    if (k != VOLUME) {
        memcpy(low, cc_adj + CC_AT[k] * CC_RECORD + 8, 4);
        memcpy(high, cc_adj + CC_AT[k] * CC_RECORD + 12, 4);
    }
    return *low >= 0 && *low < *high && *high < 1000;
}
static const struct game CC_GAME = { cc_ready, cc_idle, cc_get, cc_set, cc_limits };

/* PF 1.0.2 */
#define PF_GET      0x10c94u
#define PF_SET      0x10cacu
#define PF_IN_USE   0x10b34u                /* a setting as the game uses it, and */
#define PF_LOUD     0x69044u                /* ... sets how loud the game and the headphones are */
#define PF_STATE    0x4503b4u               /* 1 attract, 2 a game */
static const uint8_t PF_GET_IS[16] = { 0x80, 0x28, 0xdd, 0xbf, 0x03, 0x4b, 0x03, 0xeb, 0x40, 0x00, 0xb0, 0xf8, 0xa4, 0x03,
                                       0x00, 0x20 };
static const uint8_t PF_SET_IS[16] = { 0x80, 0x28, 0x2d, 0xe9, 0xf0, 0x41, 0x80, 0x46, 0x02, 0xdd, 0x00, 0x20, 0xbd, 0xe8,
                                       0xf0, 0x81 };
static const uint8_t PF_IN_USE_IS[16] = { 0x80, 0x28, 0x70, 0xb4, 0xc8, 0xbf, 0x00, 0x20, 0x66, 0xdc, 0xc2, 0x00, 0x43, 0x4b,
                                          0x11, 0x1a };
static const uint8_t PF_LOUD_IS[16] = { 0x38, 0xb5, 0x0b, 0x1e, 0x05, 0x46, 0xb8, 0xbf, 0x10, 0x4c, 0x0a, 0xdb, 0x10, 0x4a,
                                        0x02, 0x21 };
static const uint8_t PF_AT[KINDS] = { 28, 30, 50, 29, 21, 11, 83 };
#define PF_LOUD_ALSO 23                     /* the second number its menu passes with the volume */
#define PF_EXTRA_PLAYER 31                  /* extra balls in a game; 30 is for one player */
static const int PF_LIMITS[KINDS][2] = { {1, 5}, {0, 10}, {0, 15}, {0, 10}, {0, 32}, {0, 1}, {0, 1} };
static int (*pf_adj)(int), (*pf_in_use)(int);
static void (*pf_loud)(int, int);
static int (*pf_adj_set)(int, int);

static int pf_ready(void) { return *(const volatile int32_t *)(uintptr_t)PF_STATE >= 1; }
static int pf_idle(void) { return *(const volatile int32_t *)(uintptr_t)PF_STATE == 1; }
static int pf_get(int k) { return pf_adj(PF_AT[k]) & 0xffff; }
static void pf_set(int k, int v)
{
    pf_adj_set(PF_AT[k], v);
    if (k == EXTRA_BALLS) pf_adj_set(PF_EXTRA_PLAYER, v);
    if (k == VOLUME) pf_loud(pf_in_use(PF_AT[k]), pf_in_use(PF_LOUD_ALSO));
}
static int pf_limits(int k, int *low, int *high)
{
    *low = PF_LIMITS[k][0];
    *high = PF_LIMITS[k][1];
    return 1;
}
static const struct game PF_GAME = { pf_ready, pf_idle, pf_get, pf_set, pf_limits };

/* ---- the program's file ------------------------------------------------------------------------------------------ */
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
    return exe && !memcmp(exe, ELFMAG, SELFMAG) && exe[EI_CLASS] == ELFCLASS32
           && ((const Elf32_Ehdr *)exe)->e_type == ET_EXEC;
}

/* a symbol of the program (none is position independent: the value is the address; bit 0 is Thumb) */
static uint32_t exe_sym(const char *want)
{
    const Elf32_Ehdr *eh = (const Elf32_Ehdr *)exe;
    const Elf32_Shdr *sh = (const Elf32_Shdr *)(exe + eh->e_shoff);
    if (!eh->e_shoff || eh->e_shoff + (size_t)eh->e_shnum * sizeof *sh > exe_size) return 0;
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

/* are these the bytes the program's file has at this address? */
static int exe_has(uint32_t at, const uint8_t *want, size_t n)
{
    const Elf32_Ehdr *eh = (const Elf32_Ehdr *)exe;
    const Elf32_Phdr *ph = (const Elf32_Phdr *)(exe + eh->e_phoff);
    if (eh->e_phoff + (size_t)eh->e_phnum * sizeof *ph > exe_size) return 0;
    for (int i = 0; i < eh->e_phnum; i++)
        if (ph[i].p_type == PT_LOAD && at >= ph[i].p_vaddr && at + n <= ph[i].p_vaddr + ph[i].p_filesz)
            return ph[i].p_offset + (at - ph[i].p_vaddr) + n <= exe_size
                   && !memcmp(exe + ph[i].p_offset + (at - ph[i].p_vaddr), want, n);
    return 0;
}

static void *sym(const char *name) { return (void *)(uintptr_t)exe_sym(name); }

static const struct game *which(void)
{
    if ((ram = sym("CPU1Memory")) && (to_chip = (void (*)(int, int))sym("sam_fram"))) {
        if (!(to_sound = (void (*)(int))sym("audio_data_cpu_to_audio"))) to_sound = (void (*)(int))sym("dcs_data_w");
        for (unsigned i = 0; i < sizeof WPC / sizeof *WPC; i++)
            if (access(WPC[i].rom, R_OK) == 0) { wpc = &WPC[i]; return &WPC_GAME; }
        return NULL;
    }
    cc_adj_set = (void (*)(int, int))sym("z5_adj_set");
    cc_adj_get = (uint32_t (*)(int))sym("z5_adj_get");
    cc_set_volume = (void (*)(int))sym("set_volume");
    cc_sound_volume = (void (*)(int))sym("sys_sound_volume");
    cc_nvram = (uint32_t (*)(int, int))sym("nvram_read");
    cc_sys = sym("sys");
    cc_adj = sym("z5");
    if (cc_adj_set && cc_adj_get && cc_set_volume && cc_sound_volume && cc_nvram && cc_sys && cc_adj) {
        cc_adj += CC_TABLE;
        return &CC_GAME;
    }
    if (exe_has(PF_GET, PF_GET_IS, sizeof PF_GET_IS) && exe_has(PF_SET, PF_SET_IS, sizeof PF_SET_IS)
        && exe_has(PF_IN_USE, PF_IN_USE_IS, sizeof PF_IN_USE_IS) && exe_has(PF_LOUD, PF_LOUD_IS, sizeof PF_LOUD_IS)) {
        pf_in_use = (int (*)(int))(uintptr_t)(PF_IN_USE | 1);
        pf_loud = (void (*)(int, int))(uintptr_t)(PF_LOUD | 1);
        pf_adj = (int (*)(int))(uintptr_t)(PF_GET | 1);
        pf_adj_set = (int (*)(int, int))(uintptr_t)(PF_SET | 1);
        return &PF_GAME;
    }
    return NULL;
}

/* ---- the requests ------------------------------------------------------------------------------------------------ */
static uint32_t number;                     /* the last request's */
static int result, todo[KINDS];             /* -1: nothing asked of it */
static int busy;                            /* a request is being done: 1 changing, 2 waiting to look again */
static uint32_t settled;

static uint32_t now_cs(void)
{
    struct timespec t;
    syscall(SYS_clock_gettime, CLOCK_MONOTONIC, &t);
    return (uint32_t)t.tv_sec * 100u + (uint32_t)(t.tv_nsec / 10000000L);
}

static int value_of(int k)
{
    int low, high;
    return game->limits(k, &low, &high) ? game->get(k) : -1;
}

/* the number at *p (at most 9 digits), and *p behind it; -1 when there is none */
static long digits(char **p)
{
    char *from = *p;
    long v = 0;
    while (**p >= '0' && **p <= '9' && *p - from < 9) v = v * 10 + (*(*p)++ - '0');
    return *p == from ? -1 : v;
}

/* The request in ASK, when it is a new one: todo[] and number.  1 good, 0 none, -1 not understood. */
static int ask(void)
{
    char buf[256], *p = buf;
    int fd = open(ask_path, O_RDONLY | O_CLOEXEC | O_NOFOLLOW), some = 0;
    ssize_t n;
    long no;
    if (fd < 0) return 0;
    n = read(fd, buf, sizeof buf - 1);
    close(fd);
    if (n <= 0) return 0;
    buf[n] = 0;
    no = digits(&p);
    if (no <= 0 || (uint32_t)no == number) return 0;
    for (int k = 0; k < KINDS; k++) todo[k] = -1;
    for (;;) {
        int k, low, high;
        long v;
        while (*p == ' ') p++;
        if (!strncmp(p, "end", 3) && (!p[3] || p[3] == '\n')) break;
        if (!*p || *p == '\n') return 0;    /* not all there */
        for (k = 0; k < KINDS; k++) {
            size_t len = strlen(NAME[k]);
            if (!strncmp(p, NAME[k], len) && p[len] == '=') { p += len + 1; break; }
        }
        number = (uint32_t)no;
        if (k == KINDS) return -1;
        v = digits(&p);
        if (*p != ' ' || !game->limits(k, &low, &high) || v < low || v > high) return -1;
        todo[k] = (int)v;
        some = 1;
    }
    number = (uint32_t)no;
    return some ? 1 : -1;
}

static void tell(uint32_t now)
{
    char buf[512];
    int n = snprintf(buf, sizeof buf, "pad-house 1 %u %d %u %d\n", now, game->idle() ? 1 : 0, number, busy ? 0 : result);
    int fd, low, high, v;
    for (int k = 0; k < KINDS; k++)
        if (game->limits(k, &low, &high) && (v = game->get(k)) >= 0)
            n += snprintf(buf + n, sizeof buf - (size_t)n, "%s %d %d %d\n", NAME[k], v, low, high);
    fd = open(temp_path, O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC | O_NOFOLLOW, 0644);
    if (fd < 0) return;
    if (write(fd, buf, (size_t)n) == n) { close(fd); rename(temp_path, state_path); }
    else close(fd);
}

/* One step a turn of the game's loop, so the game never waits for this. */
static void turn(void)
{
    static uint32_t first, looked, told;
    uint32_t now = now_cs();
    int say = 0;
    if (!first) first = now ? now : 1;
    if (now - first < FIRST_CS || !game->ready()) return;
    if (!busy && now - looked >= LOOK_CS) {
        int a;
        looked = now;
        a = ask();
        if (a) say = 1;
        if (a < 0) result = NOT_UNDERSTOOD;
        else if (a > 0 && !game->idle()) result = IN_GAME;
        else if (a > 0) busy = 1;
    } else if (busy == 1) {
        int k = 0;
        while (k < KINDS && (todo[k] < 0 || value_of(k) == todo[k])) k++;
        if (k < KINDS && !game->idle()) { busy = 0; result = IN_GAME; say = 1; }
        else if (k < KINDS) game->set(k, todo[k]);
        else { busy = 2; settled = now; }
    } else if (busy == 2 && now - settled >= SETTLE_CS) {
        busy = 0;
        result = DONE;
        for (int k = 0; k < KINDS; k++) if (todo[k] >= 0 && value_of(k) != todo[k]) result = NOT_HELD;
        say = 1;
    }
    if (say || now - told >= TELL_CS) { told = now; tell(now); }
}

static void loop_sleeps(void)
{
    static int inside;
    int was = errno;
    if (!game || inside || syscall(SYS_gettid) != getpid()) return;
    inside = 1;
    turn();
    inside = 0;
    errno = was;
}

__attribute__((visibility("default")))
int usleep(useconds_t us)
{
    static int (*next)(useconds_t);
    if (!next) next = (int (*)(useconds_t))(uintptr_t)dlsym(RTLD_NEXT, "usleep");
    loop_sleeps();
    if (next) return next(us);
    struct timespec t = { (time_t)(us / 1000000u), (long)(us % 1000000u) * 1000L };
    return nanosleep(&t, NULL);
}

__attribute__((visibility("default")))
int clock_nanosleep(clockid_t clock, int flags, const struct timespec *t, struct timespec *left)
{
    static int (*next)(clockid_t, int, const struct timespec *, struct timespec *);
    if (!next) next = (int (*)(clockid_t, int, const struct timespec *, struct timespec *))(uintptr_t)
                      dlsym(RTLD_NEXT, "clock_nanosleep");
    loop_sleeps();
    if (next) return next(clock, flags, t, left);
    return syscall(SYS_clock_nanosleep, clock, flags, t, left) == 0 ? 0 : errno;
}

static int in_memory(const char *dir)
{
    struct statfs s;
    return statfs(dir, &s) == 0 && ((uint32_t)s.f_type == 0x01021994u || (uint32_t)s.f_type == 0x858458f6u);
}

/* The start script's own nice and sleep load this too: they are no game, and it does nothing there. */
__attribute__((constructor))
static void start(void)
{
    const char *dir = getenv("PAD_HOUSE_DIR");
    const struct game *g;
    if (!exe_map()) return;
    g = which();
    munmap(exe, exe_size);
    exe = NULL;
    if (!g) return;
    if (!dir || !*dir) {
        dir = "/dev";
        if (!in_memory(dir)) return;
    }
    snprintf(ask_path, sizeof ask_path, "%s/pad-house", dir);
    snprintf(state_path, sizeof state_path, "%s/pad-house.state", dir);
    snprintf(temp_path, sizeof temp_path, "%s.tmp", state_path);
    unlink(ask_path);                       /* one made before this start is not for it */
    game = g;
}
