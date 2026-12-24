/* padrules_z5.c - custom modes (PAD-2384) inside CGC's own "z5" game program: Cactus Canyon's pin.
 *
 * The sibling of padrules_cgc.c, for the remake that is not a WPC emulator: pin is the game itself, a C program with
 * the Williams game's rules rewritten in it.  The CGC Write builds this into pad_mods/pad_rules.so and service.sh
 * preloads it.  The rules are the same core (tools/padvm/padrules.h); padrules_data.h is the project's modes, compiled;
 * cgr_title.h is the title's program and names.
 *
 * Everything is called or read by name in pin:
 *   z5_sw_get(z5_sw_wms_to_cgc_map[lin])   a switch, 1 = closed as a person means it (optos already turned round);
 *                            lin is the WPC number counted straight through: 11..88 -> 9..72
 *   z5_lamp_override(i, on)  lamp i for the next pass to the lamp board, then the game's again: asked for every tick
 *   z5_wmsio_sol_assert(n, on)  Williams coil n in the output image the game's own IRQ has just written.  The board
 *                            gets it at the coil's own power (its PWM row and the operator's setting).
 *                            (z5_sol_fire is no use in a game: the image overrides it on every pass.)
 *   sys_sound_req(n)         one of the game's own sounds
 *   NVP_get_scores()         the scores: a 64-bit number per player, 16 bytes apart
 *   sys                      the game's state: see Z5_* below
 *
 * The rules tick on the game's own thread, about once a millisecond: z5_gameloop calls the game through three
 * pointers it keeps side by side (game_gameloop, game_gameloop_post_flip, game_gameloop_post_sleep).  The third is
 * wrapped: the game's IRQ and tasks run first, then the rules, then z5 sends the outputs to the boards.  The pointers
 * are filled at power-up, after a library's constructor, so they are taken at the first frame put on the screen.
 * A video mode (vm_cgc_runtime.h) wraps the first and third the same way.  Either may go first, each calls what it
 * found.  While a video mode plays, the rules stand still with the rest of the game.
 */
#include <dlfcn.h>
#include <elf.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

#include "cgr_title.h"

#define CGR_LOG "/tmp/pad_vm/rules.log"
#define CGR_NLIN 73                      /* the matrix 11..88 counted straight through: 9..72 */
#define CGR_NSOL 16                      /* the solenoids proper; motors, gates and flashers have other drivers */
#define CGR_GAP 250                      /* ms without a tick that is a pause (a video mode), not a slow loop */

/* "sys", the game's state */
#define Z5_FLIPPERS 0x4e                 /* 0x80 while the flippers are on */
#define Z5_TILT 0x11c
#define Z5_GAME_OVER 0x11d
#define Z5_ENDING 0x11e                  /* 1 from the last ball draining until its bonus is under way */
#define Z5_PLAYER_UP 0x11f               /* 1..4 */
#define Z5_BALL 0x120
#define Z5_NV_PLAYERS 0x44               /* nvram_read: the players in this game */
#define Z5_ADJ_BALLS 0x81                /* the operator's balls a game */

typedef void (*z5_loop_fn)(int);
static int (*z5_sw_get)(int);
static void (*z5_lamp_override)(int, int);
static int (*z5_sol_assert)(int, int);
static int (*z5_sound_req)(int);
static uint32_t (*z5_nvram_read)(int, int);
static int (*z5_get_adj_b)(int, uint8_t *);
static uint8_t *(*z5_scores)(void);
static volatile uint8_t *z5_sys;
static int32_t *z5_swmap, *z5_lpmap;
static uint32_t z5_flip_at, z5_sleep_at, z5_loop_at;
static z5_loop_fn cgr_real;
static int cgr_ready;                    /* the names are all there: the hook can be taken */

static void cgr_log(const char *line)
{
    FILE *f;
    mkdir("/tmp/pad_vm", 0777);
    f = fopen(CGR_LOG, "a");
    if (!f) return;
    fprintf(f, "[pad] %s\n", line);
    fclose(f);
}

static uint32_t cgr_mono(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (uint32_t)((unsigned long)t.tv_sec * 1000ul + (unsigned long)(t.tv_nsec / 1000000));
}

/* the program's own file, for its names and its memory's bounds */
static uint8_t *cgr_exe(size_t *size)
{
    int fd = open("/proc/self/exe", O_RDONLY);
    off_t n;
    uint8_t *m;
    if (fd < 0) return 0;
    n = lseek(fd, 0, SEEK_END);
    m = mmap(NULL, (size_t)n, PROT_READ, MAP_PRIVATE, fd, 0);
    close(fd);
    *size = (size_t)n;
    return m == MAP_FAILED ? 0 : m;
}

/* a name's address (pin is not position independent: the value is the address; bit 0 is Thumb's own) */
static uint32_t cgr_sym(const uint8_t *m, const char *want)
{
    const Elf32_Ehdr *eh = (const Elf32_Ehdr *)m;
    const Elf32_Shdr *sh = (const Elf32_Shdr *)(m + eh->e_shoff);
    int i;
    for (i = 0; i < eh->e_shnum; i++) {
        const Elf32_Sym *s;
        const char *str;
        unsigned k;
        if (sh[i].sh_type != SHT_SYMTAB) continue;
        s = (const Elf32_Sym *)(m + sh[i].sh_offset);
        str = (const char *)(m + sh[sh[i].sh_link].sh_offset);
        for (k = 0; k < sh[i].sh_size / sizeof(Elf32_Sym); k++)
            if (s[k].st_value && !strcmp(str + s[k].st_name, want)) return s[k].st_value;
    }
    return 0;
}

/* ------------------------------------------------------------------ the rules' clock -- */

static uint32_t cgr_now = 1;             /* game time: it stands still while a video mode has the game paused */

/* ------------------------------------------------------------------ the game, read and paid -- */

static int cgr_players_raw(void)
{
    int n = (int)(z5_nvram_read(Z5_NV_PLAYERS, 1) & 0xff);
    return n >= 1 && n <= 4 ? n : 0;
}
static int cgr_up_raw(void) { int up = z5_sys[Z5_PLAYER_UP], n = cgr_players_raw(); return up >= 1 && up <= n ? up : 1; }

static int64_t cgr_score_of(int player)
{
    const uint8_t *s = z5_scores();
    int64_t v = 0;
    if (s) memcpy(&v, s + 16 * player, 8);
    return v;
}

/* ------------------------------------------------------------------ outputs the rules own -- */

static int8_t cgr_lamp_own[90];          /* by WPC number: -1 the game's, 0 off, 1 on */
static uint32_t cgr_coil_until[CGR_NSOL + 1];
static uint8_t cgr_coil_held[CGR_NSOL + 1], cgr_coil_was[CGR_NSOL + 1];

static int cgr_lin(int wpc) { return (wpc / 10 - 1) * 8 + wpc % 10; }      /* 11 -> 1 .. 88 -> 64 */

static void cgr_outputs(int ours)
{
    int n;
    for (n = 11; ours && n <= 88; n++)
        if (cgr_lamp_own[n] >= 0 && n % 10 >= 1 && n % 10 <= 8) {
            int i = z5_lpmap[cgr_lin(n)];
            if (i >= 0) z5_lamp_override(i, cgr_lamp_own[n]);
        }
    for (n = 1; n <= CGR_NSOL; n++) {
        int on = ours && (cgr_coil_held[n] || (int32_t)(cgr_coil_until[n] - cgr_now) > 0);
        if (on) z5_sol_assert(n, 1);
        else if (cgr_coil_was[n]) z5_sol_assert(n, 0);      /* once: then the game's again */
        cgr_coil_was[n] = (uint8_t)on;
    }
}

/* ------------------------------------------------------------------ the rules' host -- */

static int cgr_in_game, cgr_live;        /* live: a ball in play (served, not tilted, not ending) */

static uint32_t prh_ms(void) { return cgr_now; }
static int prh_player(void) { return cgr_up_raw() - 1; }
static int prh_players(void) { int n = cgr_players_raw(); return n ? n : 1; }
static int prh_ball(void) { return cgr_live ? (z5_sys[Z5_BALL] ? z5_sys[Z5_BALL] : 1) : 0; }
static int prh_balls(void)
{
    uint8_t n = 0;
    z5_get_adj_b(Z5_ADJ_BALLS, &n);
    return n >= 1 && n <= 10 ? n : 0;
}
static uint64_t prh_score(void) { return (uint64_t)cgr_score_of(cgr_up_raw() - 1); }
static void prh_award(uint32_t p)
{
    uint8_t *s = z5_scores();
    int64_t v;
    if (!s) return;
    s += 16 * (cgr_up_raw() - 1);
    memcpy(&v, s, 8);
    v += (int64_t)p;                     /* as the game's own sys_add_points does */
    memcpy(s, &v, 8);
}
static void prh_lamp(int id, int on, uint32_t rgb)
{
    (void)rgb;                           /* the game's lamps are single colour */
    if (id >= 11 && id <= 88) cgr_lamp_own[id] = (int8_t)(on < 0 ? -1 : on ? 1 : 0);
}
static void prh_coil(int id, int ms) { if (id >= 1 && id <= CGR_NSOL) cgr_coil_until[id] = cgr_now + (uint32_t)ms; }
static void prh_hold(int id, int on) { if (id >= 1 && id <= CGR_NSOL) cgr_coil_held[id] = (uint8_t)(on != 0); }
static void prh_sound(int id) { if (id > 0) z5_sound_req(id); }
static int prh_ball_save(int s) { (void)s; return 0; }       /* the game keeps its ball save to itself */
static int prh_busy(void) { return 0; }
static void prh_say(const char *l)
{
    char line[300];
    if (!strncmp(l, "[pad] ", 6)) l += 6;                    /* the core's own mark: one is enough */
    snprintf(line, sizeof line, "%s: %s", CGR_SLUG, l);
    cgr_log(line);
}

#include "padrules.h"
#include "padrules_data.h"

/* ------------------------------------------------------------------ one tick on the game's thread -- */

static uint8_t cgr_sw_was[CGR_NLIN];
static int cgr_closed(int lin) { int i = z5_swmap[lin]; return i >= 0 && i <= 0x60 && z5_sw_get(i) == 1; }
static int cgr_wpc(int lin) { return ((lin - 9) / 8 + 1) * 10 + (lin - 9) % 8 + 1; }      /* 9 -> 11 .. 72 -> 88 */
static void cgr_seed(void) { int l; for (l = 9; l < CGR_NLIN; l++) cgr_sw_was[l] = (uint8_t)cgr_closed(l); }

static void cgr_ball_over(void)
{
    if (cgr_live) { pr_ball_end(); cgr_live = 0; }
}

static void cgr_tick(void)
{
    static uint32_t last;
    static int begun, frozen, up_was, tilt_was;
    static volatile int *vm_playing;
    uint32_t t = cgr_mono(), gap = t - last;
    int lin, players;

    if (!begun) {
        begun = 1; gap = 0;
        vm_playing = (volatile int *)dlsym(RTLD_DEFAULT, "pad_vm_playing");
        memset(cgr_lamp_own, -1, sizeof cgr_lamp_own);
        cgr_seed();
        pr_init(&PR_DATA);
        PR_SAY("%d custom modes ready in the game program (Chicago Gaming)", PR_DATA.count);
    }
    last = t;
    if (vm_playing && *vm_playing) {     /* a video mode has the game paused: let go of everything and wait */
        if (!frozen) cgr_outputs(0);
        frozen = 1;
        return;
    }
    if (frozen || gap > CGR_GAP) { cgr_seed(); frozen = 0; gap = 1; }
    cgr_now += gap;

    /* the game: its own flags say when it starts and ends, and each ball with it */
    players = z5_sys[Z5_GAME_OVER] ? 0 : cgr_players_raw();
    if (players && !cgr_in_game) {
        cgr_in_game = 1; cgr_live = 0;
        pr_game_start();
    } else if (!players && cgr_in_game) {
        cgr_ball_over();
        cgr_in_game = 0;
        pr_game_end();
    }
    if (cgr_in_game) {
        int tilt = z5_sys[Z5_TILT] != 0;
        if (tilt && !tilt_was && cgr_live) { pr_tilt(); cgr_live = 0; }
        if (z5_sys[Z5_ENDING] || (cgr_live && cgr_up_raw() != up_was)) cgr_ball_over();
        tilt_was = tilt;
        if (!cgr_live && !tilt && !z5_sys[Z5_ENDING] && (z5_sys[Z5_FLIPPERS] & 0x80)) {
            cgr_live = 1;                /* the game turns the flippers off as a ball ends and on as the next starts */
            up_was = cgr_up_raw();
            pr_ball_start();
        }
    }
    for (lin = 9; lin < CGR_NLIN; lin++) {
        int c = cgr_closed(lin);
        if (c && !cgr_sw_was[lin] && cgr_live) pr_switch(cgr_wpc(lin));
        cgr_sw_was[lin] = (uint8_t)c;
    }
    pr_tick();
    cgr_outputs(1);
}

static void cgr_post_sleep(int a)
{
    cgr_real(a);                         /* the game's 1 ms IRQ and its tasks (or a video mode's hold on them) */
    cgr_tick();
}

/* ------------------------------------------------------------------ the hook -- */

/* the three pointers side by side in pin's memory: the middle one is always the game's own, the outer two may be
 * a video mode's, which lie outside pin */
static int cgr_ours(const uint8_t *m, uint32_t a)
{
    const Elf32_Phdr *ph = (const Elf32_Phdr *)(m + ((const Elf32_Ehdr *)m)->e_phoff);
    int i;
    for (i = 0; i < ((const Elf32_Ehdr *)m)->e_phnum; i++)
        if (ph[i].p_type == PT_LOAD && a >= ph[i].p_vaddr && a - ph[i].p_vaddr < ph[i].p_memsz) return 1;
    return 0;
}
static int cgr_slot(const uint8_t *m, uint32_t v, uint32_t own) { return (v | 1) == own || (v > 0xffff && !cgr_ours(m, v)); }

static void cgr_take_hook(void)
{
    static int tries;
    const Elf32_Phdr *ph;
    uint32_t *found = 0;
    size_t size = 0;
    uint8_t *m;
    int i;
    if (cgr_real || !cgr_ready) return;
    if (++tries > 600) {
        cgr_log(CGR_SLUG ": the game's loop was not found: the custom modes stay off");
        cgr_ready = 0;
        return;
    }
    if (!(m = cgr_exe(&size))) return;
    ph = (const Elf32_Phdr *)(m + ((const Elf32_Ehdr *)m)->e_phoff);
    for (i = 0; i < ((const Elf32_Ehdr *)m)->e_phnum && !found; i++) {
        uint32_t *w, *end;
        if (ph[i].p_type != PT_LOAD || !(ph[i].p_flags & PF_W)) continue;
        w = (uint32_t *)(uintptr_t)((ph[i].p_vaddr + 3) & ~3u);
        end = (uint32_t *)(uintptr_t)(ph[i].p_vaddr + ph[i].p_memsz - 8);
        for (; w < end && !found; w++)
            if ((w[1] | 1) == z5_flip_at && cgr_slot(m, w[0], z5_loop_at) && cgr_slot(m, w[2], z5_sleep_at)) found = w;
    }
    munmap(m, size);
    if (!found) return;
    cgr_real = (z5_loop_fn)(uintptr_t)found[2];
    found[2] = (uint32_t)(uintptr_t)cgr_post_sleep;
}

int drmModeSetCrtc(int fd, uint32_t crtc, uint32_t fb, uint32_t x, uint32_t y, uint32_t *conns, int n, void *mode)
{
    static int (*real)(int, uint32_t, uint32_t, uint32_t, uint32_t, uint32_t *, int, void *);
    if (!real)
        real = (int (*)(int, uint32_t, uint32_t, uint32_t, uint32_t, uint32_t *, int, void *))dlsym(RTLD_NEXT, "drmModeSetCrtc");
    cgr_take_hook();
    return real ? real(fd, crtc, fb, x, y, conns, n, mode) : -1;
}

#define CGR_TAKE(var, type, name) ((var = (type)(uintptr_t)cgr_sym(m, name)) != 0)

__attribute__((constructor)) static void cgr_init(void)
{
    char exe[256];
    const char *base;
    size_t size = 0;
    uint8_t *m;
    int ok;
    ssize_t n = readlink("/proc/self/exe", exe, sizeof exe - 1);
    if (n <= 0) return;
    exe[n] = 0;
    base = strrchr(exe, '/');
    if (strcmp(base ? base + 1 : exe, CGR_PROGRAM)) return;  /* the start script's nice, and anything else */
    if (!(m = cgr_exe(&size))) return;
    ok = CGR_TAKE(z5_sw_get, int (*)(int), "z5_sw_get") &&
         CGR_TAKE(z5_lamp_override, void (*)(int, int), "z5_lamp_override") &&
         CGR_TAKE(z5_sol_assert, int (*)(int, int), "z5_wmsio_sol_assert") &&
         CGR_TAKE(z5_sound_req, int (*)(int), "sys_sound_req") &&
         CGR_TAKE(z5_nvram_read, uint32_t (*)(int, int), "nvram_read") &&
         CGR_TAKE(z5_get_adj_b, int (*)(int, uint8_t *), "sys_get_adj_b") &&
         CGR_TAKE(z5_scores, uint8_t *(*)(void), "NVP_get_scores") &&
         CGR_TAKE(z5_sys, volatile uint8_t *, "sys") &&
         CGR_TAKE(z5_swmap, int32_t *, "z5_sw_wms_to_cgc_map") &&
         CGR_TAKE(z5_lpmap, int32_t *, "z5_lp_wms_to_cgc_map") &&
         CGR_TAKE(z5_loop_at, uint32_t, "game_gameloop") &&
         CGR_TAKE(z5_flip_at, uint32_t, "game_gameloop_post_flip") &&
         CGR_TAKE(z5_sleep_at, uint32_t, "game_gameloop_post_sleep");
    munmap(m, size);
    if (!ok) {
        cgr_log(CGR_SLUG ": this program is not the remake the modes were built for: they stay off");
        return;
    }
    z5_loop_at |= 1; z5_flip_at |= 1; z5_sleep_at |= 1;
    cgr_ready = 1;
}
