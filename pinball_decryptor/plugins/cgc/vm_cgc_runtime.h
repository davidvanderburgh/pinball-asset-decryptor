/* vm_cgc_runtime.h - a video mode on a Chicago Gaming remake (PAD-1676): the video mode engine played inside the real
 * game, drawn as coloured dots over the remake's dot-matrix display.
 *
 * The CGC Write builds it (plugins/cgc/video_mode_build.py) into pad_video_modes.so beside the game program, and the
 * game folder's launch.sh preloads it (LD_PRELOAD, the program only). pad_video_modes.c, written by the build, is
 *
 *     #include "include/vm_engine.c"      the engine, the same C the app's player is built from
 *     #include "include/vm_pays.h"        what a play pays (PAD-1668): the app player's own calculator
 *     #include "include/vm_dots.c"        the dots renderer, the same C as the app's dots preview
 *     #include "include/vmc_data.h"       the compiled pack, its dots picture set, its bands, what it pays, the title's
 *                                         addresses (cgc/video_modes.py TITLES)
 *     #include "include/vm_cgc_runtime.h" this file
 *
 * Two engines (VMC_ENGINE_Z5, PAD-1695). Medieval Madness, Attack From Mars and Monster Bash run emumm, below. Cactus
 * Canyon runs pin, CGC's own C engine (a FreeWPC-like game, no 6809): it is read through its own functions by name
 * (its switches by WPC number through its own map, its players, its 64-bit scores, its "sys" state), paused by taking
 * two of its game loop's hooks (vmc_z5_loop, vmc_z5_post_sleep: the game's tasks stand still, its 1 ms IRQ still ends
 * every coil pulse) with its flippers off by its own sys_flippers_off, and drawn the same way at drmModeSetCrtc.
 *
 * Pedretti's Tales of the Arabian Nights (VMC_ENGINE_Z5_A64, PAD-2510) is that engine built for a 64-bit Raspberry Pi.
 * The app has no compiler for it, so one library is built once (tools/pedretti_emu/modes/build_totan.py) and holds the
 * custom modes too (padrules_z5.c, which opens it: vmc_ped_start, and calls it once a frame: vmc_ped_frame). There the
 * project's video mode is data (struct vmc_block, written by plugins/pedretti/video_modes.py), the program exports its
 * names, and the picture going out is found in the program's own list of them instead of by wrapping libdrm.
 *
 * What lights one (VMC_LIGHT_EVERY): Medieval Madness's own video mode (below); the other three have none to take over
 * (Attack From Mars's SAUCER ATTACK is a random scoop award played on the spot), so every VMC_LIGHT_EVERYth ball a
 * player puts in the title's hold, counted from the game's start, starts one.
 *
 * The 6809 remakes' program (emumm) is a WPC-95 emulator: a 6809 running the Williams ROM, CGC's LCD, menus and sound
 * on top, one thread. Everything here happens on that thread, at the two places the program already calls:
 *
 *   sam_dmd_need_override()  CGC's own check "is my menu (or an error screen) up?". While it says yes, the main loop
 *                            stops stepping the 6809 and draws CGC's overlay instead: the Williams game is frozen where
 *                            it stands - the ball held, the flippers and every rule still. It is rewritten (by name,
 *                            the program keeps its symbols) to also say yes while a video mode plays: the same pause
 *                            CGC's menu uses, nothing new asked of the machine.
 *   drmModeSetCrtc()         libdrm's call that puts a finished frame on the LCD, once a frame. Wrapped (the library
 *                            is preloaded): before the frame goes out, the engine runs the steps wall time owes it
 *                            (60 a second, at most 4 a frame), the dots renderer draws the list as 128 x 32 dots and
 *                            they are painted over the DMD's place on the frame, dot for dot on the remake's own grid.
 *
 * A play, start to finish:
 *   start      in a game (the ROM's players count 1-4), the game's own video mode lit (its ROM's flag: on Medieval
 *              Madness, spelling F-I-R-E as often as its LANE VIDEO setting asks), and the ball settled in the title's
 *              hold (Medieval Madness: the LEFT POPPER): the game's own video mode is put out (its flag cleared, so
 *              it never plays as well) and ours starts with the game frozen. /tmp/pad_vm/start starts one now (in a
 *              game; the proof's trigger).
 *   each frame the buttons: the left and right flipper buttons and the launch button as Action, read as levels from
 *              the program's own switch state (the Williams game sees none of it while frozen).
 *   the end    the engine's flow ends (won or lost): its score is paid into the player's score (the ROM's own BCD, as
 *              vm_pays.h reckons the document's pays from every step's events, as the app's player does: its points; the
 *              add-a-balls, extra balls and jackpots it counts are logged, not given: each needs the ROM's own rules), the freeze lifts, and the game goes on where it
 *              stood - the ball kicked out of the hold by the game's own rules.
 *   from outside  CGC's menu or an error screen coming up, or the game no longer in play: the play ends with the
 *              same clean-up and no award.
 * The end line is vmrun's own: "vm <slug>: END steps=N hash=H outcome=O score=S paid=P (why)" in /tmp/pad_vm/vm.log.
 *
 * For the emulator proof only, read at the start and never present on a machine: /tmp/pad_vm/<slug>.replay (the
 * buttons and the clip-ended bit from <slug>.inputs, one byte a step, the app player's recording) and
 * /tmp/pad_vm/<slug>.holds (step numbers: the engine stops after that many steps, "held at step N", its dots stay on
 * the glass until /tmp/pad_vm/<slug>.go appears).
 *
 * Nothing here allocates on the frame path or blocks; the mode rules (no malloc in the engine, no floats). */
#ifndef VM_CGC_RUNTIME_H
#define VM_CGC_RUNTIME_H

#include <dlfcn.h>
#include <elf.h>
#include <fcntl.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

#define VMC_DIR "/tmp/pad_vm"
#define VMC_STEPS_PER_FRAME 4
#define VMC_NO_FILE_CLIP_STEPS 120     /* a clip card stands as the engine's card this long (no clips on a dots panel) */
#define VMC_HOLD_SETTLE_MS 300         /* the ball sits in the hold this long before the mode starts */
#define VMC_REPLAY_CAP 65536
#define VMC_HOLDS_MAX 32
#define VMC_BUFS 8

static vm_engine vmc_e;
static vm_dots_pic vmc_pics[VMD_MAX_PICS];
static vm_dots_cfg vmc_cfg;
static uint8_t vmc_dots[VMD_W * VMD_H * 3];
/* PAD-1849: won or lost, the play's last dots stay VMT_MS (vm_total.h) with the points it pays over them, the game
 * still frozen, before it pays and the game goes on (when; 0 not) */
static unsigned long vmc_tot_at;
static const char *vmc_tot_word;
static int vmc_ready, vmc_on;
volatile int pad_vm_playing;               /* 1 while a play runs: the custom modes' library reads it (PAD-2384) */
static unsigned long vmc_t0, vmc_steps, vmc_hold_since;
static int32_t vmc_clip = -1;
static uint32_t vmc_clip_step;
static vm_pay_table vmc_pt;          /* PAD-1668: the document's pays, compiled */
static vm_pays vmc_py;
/* the proof's replay and holds */
static unsigned char vmc_rec[VMC_REPLAY_CAP];
static unsigned long vmc_nrec, vmc_hold[VMC_HOLDS_MAX];
static int vmc_replay, vmc_nhold, vmc_held;

#ifndef VMC_ENGINE_Z5
#define VMC_ENGINE_Z5 0                 /* 1: Cactus Canyon's pin (CGC's own engine), 0: emumm (a 6809 and the ROM) */
#endif
#ifndef VMC_ENGINE_Z5_A64
#define VMC_ENGINE_Z5_A64 0             /* 1: with VMC_ENGINE_Z5, Pedretti's 64-bit pp */
#endif
#ifndef VMC_LIGHT_EVERY
#define VMC_LIGHT_EVERY 0               /* 0: the game's own video mode lights ours; N: every Nth ball in the hold */
#endif
#ifndef VMC_DMD_CELL
#define VMC_DMD_CELL VMC_DMD_PITCH      /* one lamp of the remake's grid: 5 on Cactus Canyon's 256 x 64 panel */
#endif
#define VMC_MAX_PLAYERS 4

#if VMC_ENGINE_Z5_A64
/* the project's video mode, as data: this, then the bands (phase, rows: two int32 each), the pays, the pack, the dots
 * picture set, each from a multiple of 16 (plugins/pedretti/video_modes.py block()) */
struct vmc_block { char mark[4]; uint32_t len; int32_t band_top; uint32_t nbands, npays, pack_len, set_len, spare;
                   char slug[64], title[64]; };
static const struct vmc_block *vmc_blk;
static const int32_t *vmc_blk_bands, *vmc_blk_pays;
static const uint8_t *vmc_blk_pack, *vmc_blk_set;
#define VMC_SLUG (vmc_blk->slug)
#define VMC_TITLE (vmc_blk->title)
#define VMC_BAND_TOP (vmc_blk->band_top)
#define VMC_NPAYS ((int)vmc_blk->npays)
#define VMC_PAYS vmc_blk_pays
#define VMC_PACK vmc_blk_pack
#define VMC_PACK_LEN (vmc_blk->pack_len)
#define VMC_SET vmc_blk_set
#define VMC_SET_LEN (vmc_blk->set_len)
#else
#define VMC_PACK_LEN ((uint32_t)sizeof VMC_PACK)
#define VMC_SET_LEN ((uint32_t)sizeof VMC_SET)
#endif

/* the program's own functions and memory, found by name */
typedef int (*vmc_int_fn)(void);
typedef int (*vmc_sys_fn)(int, int);
typedef int (*vmc_pf_fn)(int);
typedef void (*vmc_void_fn)(void);
typedef void (*vmc_loop_fn)(int);
static vmc_int_fn vmc_spi_errors, vmc_menu_active;
#if VMC_ENGINE_Z5
typedef uint32_t (*vmc_nvr_fn)(int, int);
typedef uint8_t *(*vmc_ptr_fn)(void);
#if VMC_ENGINE_Z5_A64
typedef uintptr_t vmc_word;
static vmc_pf_fn vmc_swmap_fn, vmc_flip_get; /* a WPC linear number to its input; a flipper button by its own number */
typedef uint8_t *(*vmc_buf_fn)(int);
static vmc_buf_fn vmc_buffer;           /* drm_get_buffer(0..2): the memory of a screen picture */
static uint8_t *vmc_z5;
#define VMC_Z5_HOOKS (0x60000 + 28848)  /* in "z5": the three hooks */
#define VMC_Z5_FLIPS 0x6a
#define VMC_Z5_TILT 0x16c
#else
typedef uint32_t vmc_word;
static int32_t *vmc_swmap;              /* z5_sw_wms_to_cgc_map[WPC linear number]: the input, -1 for none */
#define VMC_Z5_FLIPS 0x4e
#define VMC_Z5_TILT 0x11c
#endif
#define VMC_Z5_OVER (VMC_Z5_TILT + 1)
#define VMC_Z5_UP (VMC_Z5_TILT + 3)
static vmc_pf_fn vmc_sw_get;            /* z5_sw_get(input): the logical state the game reads, 1 = active */
static vmc_nvr_fn vmc_nvram_read;       /* nvram_read(0x44, 1): the players in this game */
static vmc_ptr_fn vmc_scores;           /* NVP_get_scores(): 16 bytes a player, the score an int64 first */
static vmc_void_fn vmc_flips_off, vmc_flips_on, vmc_irq, vmc_zero_cross;
static vmc_loop_fn vmc_real_loop, vmc_real_post_sleep;
static vmc_word *vmc_hooks;             /* z5_gameloop's hooks: game_gameloop, ..._post_flip, ..._post_sleep */
static vmc_word vmc_loop_fn_at, vmc_flip_fn_at, vmc_sleep_fn_at;
static uint8_t *vmc_sysv;               /* "sys": the game's state (+0x4e flippers on, +0x11c tilt, +0x11d game over,
                                           +0x11f player up, +0x112 the task loop's heartbeat: below; VMC_Z5_*) */
static int vmc_flips_were_on;
/* sys_exec (the game's task loop) zeroes sys+0x112 every pass; its 1 ms IRQ adds one every 8 ms and, at 128 (about a
 * second), calls fatal(ER_EXEC_LOCKUP_DETECTED_BY_IRQ, 8074) - so a play that holds the tasks still beats it itself */
#if VMC_ENGINE_Z5_A64
#define VMC_Z5_EXEC_ALIVE 0x162
#else
#define VMC_Z5_EXEC_ALIVE 0x112
#endif
/* the switch edges its IRQ debounces for the task loop to act on, measured against sw_logical (one byte a column, the
 * ninth the cabinet: Start, the flipper buttons). While a play runs they are dropped: Start is our Action button, and a
 * press the game acted on after the play would add a player (found on the rig: 2 players became 3) */
#if VMC_ENGINE_Z5_A64
#define VMC_Z5_SW_BYTES 8                /* no ninth here */
#else
#define VMC_Z5_SW_BYTES 9
#endif
static uint8_t *vmc_sw_edges[3];        /* sw_1_hit, sw_valid_hit, sw_return */
#else
static vmc_sys_fn vmc_get_sys;
static vmc_pf_fn vmc_get_pf;
static uint8_t *vmc_ram;                /* CPU1Memory: the 6809's address space */
#endif
static unsigned vmc_count[VMC_MAX_PLAYERS + 1];   /* balls settled in the hold this game, a player (VMC_LIGHT_EVERY) */
static int vmc_settled;

#if !VMC_ENGINE_Z5_A64
/* the frame buffers, followed from libdrm's calls */
static int vmc_drm_fd = -1;
static struct { uint32_t handle; uint64_t offset; } vmc_maps[VMC_BUFS];
static struct { uint64_t offset; uint8_t *p; } vmc_mmaps[VMC_BUFS];
static struct { uint32_t id, handle, pitch, w, h; } vmc_fbs[VMC_BUFS];
static int vmc_nmaps, vmc_nmmaps, vmc_nfbs;
#endif

static void vmc_log(const char *fmt, ...)
{
    FILE *f;
    va_list ap;
    mkdir(VMC_DIR, 0777);
    f = fopen(VMC_DIR "/vm.log", "a");
    if (!f) return;
    va_start(ap, fmt);
    vfprintf(f, fmt, ap);
    va_end(ap);
    fputc('\n', f);
    fclose(f);
}

static unsigned long vmc_ms(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (unsigned long)t.tv_sec * 1000ul + (unsigned long)(t.tv_nsec / 1000000);
}

static int vmc_exists(const char *path) { struct stat st; return stat(path, &st) == 0; }

/* ------------------------------------------------------------------ the program's symbols -- */

#if VMC_ENGINE_Z5_A64
static uintptr_t vmc_sym(const char *want) { return (uintptr_t)dlsym(RTLD_DEFAULT, want); }     /* pp exports its own */
#else
static uint32_t vmc_sym(const char *want)
{
    int fd = open("/proc/self/exe", O_RDONLY);
    uint32_t got = 0;
    off_t size;
    uint8_t *m;
    Elf32_Ehdr *eh;
    Elf32_Shdr *sh;
    int i;
    if (fd < 0) return 0;
    size = lseek(fd, 0, SEEK_END);
    m = mmap(NULL, (size_t)size, PROT_READ, MAP_PRIVATE, fd, 0);
    close(fd);
    if (m == MAP_FAILED) return 0;
    eh = (Elf32_Ehdr *)m;
    sh = (Elf32_Shdr *)(m + eh->e_shoff);
    for (i = 0; i < eh->e_shnum && !got; i++) {
        Elf32_Sym *s;
        const char *str;
        unsigned k;
        if (sh[i].sh_type != SHT_SYMTAB) continue;
        s = (Elf32_Sym *)(m + sh[i].sh_offset);
        str = (const char *)(m + sh[sh[i].sh_link].sh_offset);
        for (k = 0; k < sh[i].sh_size / sizeof(Elf32_Sym); k++)
            if (s[k].st_value && !strcmp(str + s[k].st_name, want)) { got = s[k].st_value; break; }
    }
    munmap(m, (size_t)size);
    return got;
}

/* the program's function at a (Thumb or ARM entry) made to jump to fn, which takes the same arguments */
static int vmc_patch(uint32_t a, void *fn)
{
    long pg = sysconf(_SC_PAGESIZE);
    uintptr_t p = a & ~1u, base = p & ~(uintptr_t)(pg - 1);
    uint32_t to = (uint32_t)(uintptr_t)fn;
    if (!a || mprotect((void *)base, (size_t)pg * 2, PROT_READ | PROT_WRITE | PROT_EXEC)) return 0;
    if (a & 1) {
        uint16_t *t = (uint16_t *)p;
        if (p & 2) *t++ = 0xbf00;                       /* nop: the literal must be word aligned */
        t[0] = 0xf8df; t[1] = 0xf000;                   /* ldr.w pc, [pc, #0] */
        memcpy(t + 2, &to, 4);
    } else {
        uint32_t *w = (uint32_t *)p;
        w[0] = 0xe51ff004;                              /* ldr pc, [pc, #-4] */
        w[1] = to;
    }
    mprotect((void *)base, (size_t)pg * 2, PROT_READ | PROT_EXEC);
    __builtin___clear_cache((char *)p, (char *)p + 12);
    return 1;
}
#endif

/* ------------------------------------------------------------------ the game, read and paid -- */

#if VMC_ENGINE_Z5
/* Cactus Canyon: pin is a C program (a FreeWPC-like engine, no 6809), read through its own functions and its "sys" */

static int vmc_players(void)
{
    int n = vmc_nvram_read ? (int)(vmc_nvram_read(0x44, 1) & 0xff) : 0;
    return n >= 1 && n <= VMC_MAX_PLAYERS ? n : 0;
}

static int vmc_in_game(void)
{
    return vmc_sysv && !vmc_sysv[VMC_Z5_OVER] && !vmc_sysv[VMC_Z5_TILT] && vmc_players();
}

static int vmc_player_up(void)
{
    int up = vmc_sysv ? vmc_sysv[VMC_Z5_UP] : 1, n = vmc_players();
    return up >= 1 && up <= n ? up : 1;
}

/* add `points` to the player's score: pin keeps it as a 64-bit number, its own sys_add_points adds the same way */
static void vmc_pay(uint64_t points, int player)
{
    uint8_t *s = vmc_scores ? vmc_scores() : NULL;
    int64_t v;
    if (!s) return;
    s += 16 * (player - 1);
    memcpy(&v, s, 8);
    v += (int64_t)points;
    memcpy(s, &v, 8);
}

/* a switch by its WPC number as pin reads it (the WPC linear numbering: matrix 11..88 = 9..72, flippers 0x81..) */
static int vmc_switch(int linear)
{
#if VMC_ENGINE_Z5_A64
    int in;
    if (linear > 0x80) return vmc_flip_get(linear) != 0;               /* the game's own test of a flipper button */
    in = vmc_swmap_fn(linear);
    return in >= 0 && in <= 0x50 && vmc_sw_get(in) == 1;
#else
    int32_t in = vmc_swmap && linear > 0 && linear < 0x100 ? vmc_swmap[linear] : -1;
    return in >= 0 && in <= 0x60 && vmc_sw_get ? vmc_sw_get(in) == 1 : 0;
#endif
}

static int vmc_in_hold(void) { return vmc_switch(VMC_HOLD_LINEAR); }

static uint32_t vmc_buttons(void)
{
    uint32_t in = 0;
    if (vmc_switch(VMC_LEFT_LINEAR)) in |= VM_IN_LEFT;
    if (vmc_switch(VMC_RIGHT_LINEAR)) in |= VM_IN_RIGHT;
    if (vmc_switch(VMC_ACTION_LINEAR)) in |= VM_IN_ACTION;
    return in;
}

static int vmc_game_lit(void) { return 0; }
static void vmc_put_out(void) { }
static int vmc_outside(void) { return (vmc_menu_active && vmc_menu_active()) || (vmc_spi_errors && vmc_spi_errors()); }

/* The freeze. z5_gameloop calls the game through three hooks it keeps in memory: game_gameloop (the game's tasks
 * set up, its DMD drawn, its sounds asked for), game_gameloop_post_flip and game_gameloop_post_sleep (the game's 1 ms
 * IRQ - switches scanned, coils timed, lamps - then its tasks run). While a play runs the first does nothing and the
 * last runs only the IRQ, exactly as the game's own: the game's rules, its timers, its kickouts and its ball search
 * stand still where they are while every coil still ends its pulse; pin's own layer (the boards, the sound mixer,
 * CGC's menu) runs on. */
static void vmc_z5_loop(int a)
{
    if (!vmc_on) vmc_real_loop(a);
}

static void vmc_z5_post_sleep(int a)
{
    int i;
    if (!vmc_on) { vmc_real_post_sleep(a); return; }
    if (vmc_sysv) vmc_sysv[VMC_Z5_EXEC_ALIVE] = 0;    /* what sys_exec would do: the game is paused, not locked up */
    if (!(a & 7)) vmc_zero_cross();
    vmc_irq();
    for (i = 0; i < 3; i++)                            /* what was pressed while it played never reaches the game */
        memset(vmc_sw_edges[i], 0, VMC_Z5_SW_BYTES);
}

#if VMC_ENGINE_Z5_A64
/* the three hooks are at a fixed place in "z5"; the middle one tells that they are filled in, and that this is the
 * program the place was read from. Taken before the custom modes take the last one: theirs then calls ours. */
static int vmc_take_freeze(void)
{
    vmc_word *w = (vmc_word *)(void *)(vmc_z5 + VMC_Z5_HOOKS);
    if (vmc_hooks) return 1;
    if (w[1] != vmc_flip_fn_at || w[0] != vmc_loop_fn_at || w[2] != vmc_sleep_fn_at) return 0;
    vmc_hooks = w;
    vmc_real_loop = (vmc_loop_fn)w[0];
    vmc_real_post_sleep = (vmc_loop_fn)w[2];
    w[0] = (vmc_word)vmc_z5_loop;
    w[2] = (vmc_word)vmc_z5_post_sleep;
    vmc_log("vm %s: the game's loop is ours to pause", VMC_SLUG);
    return 1;
}
#else
/* outside pin's own memory: another library's wrapper round a hook (the custom modes', padrules_z5.c) */
static int vmc_foreign(const uint8_t *m, uint32_t a)
{
    const Elf32_Ehdr *eh = (const Elf32_Ehdr *)m;
    const Elf32_Phdr *ph = (const Elf32_Phdr *)(m + eh->e_phoff);
    int i;
    for (i = 0; i < eh->e_phnum; i++)
        if (ph[i].p_type == PT_LOAD && a >= ph[i].p_vaddr && a - ph[i].p_vaddr < ph[i].p_memsz) return 0;
    return a > 0xffff;
}

/* the three hooks side by side in pin's memory (set at power-up, before the first frame): take the first and last.
 * The custom modes may hold the last one already: theirs is called in its place, and calls the game's. */
static int vmc_take_freeze(void)
{
    int fd, i;
    off_t size;
    uint8_t *m;
    Elf32_Ehdr *eh;
    Elf32_Phdr *ph;
    if (vmc_hooks) return 1;
    if ((fd = open("/proc/self/exe", O_RDONLY)) < 0) return 0;
    size = lseek(fd, 0, SEEK_END);
    m = mmap(NULL, (size_t)size, PROT_READ, MAP_PRIVATE, fd, 0);
    close(fd);
    if (m == MAP_FAILED) return 0;
    eh = (Elf32_Ehdr *)m;
    ph = (Elf32_Phdr *)(m + eh->e_phoff);
    for (i = 0; i < eh->e_phnum && !vmc_hooks; i++) {
        uint32_t *w, *end;
        if (ph[i].p_type != PT_LOAD || !(ph[i].p_flags & PF_W)) continue;
        w = (uint32_t *)(uintptr_t)(ph[i].p_vaddr & ~3u);
        end = (uint32_t *)(uintptr_t)(ph[i].p_vaddr + ph[i].p_memsz - 8);
        for (; w < end; w++)
            if ((w[0] | 1) == vmc_loop_fn_at && (w[1] | 1) == vmc_flip_fn_at &&
                ((w[2] | 1) == vmc_sleep_fn_at || vmc_foreign(m, w[2]))) {
                vmc_hooks = w;
                break;
            }
    }
    munmap(m, (size_t)size);
    if (!vmc_hooks) return 0;
    vmc_real_loop = (vmc_loop_fn)(uintptr_t)vmc_hooks[0];
    vmc_real_post_sleep = (vmc_loop_fn)(uintptr_t)vmc_hooks[2];
    vmc_hooks[0] = (uint32_t)(uintptr_t)vmc_z5_loop;
    vmc_hooks[2] = (uint32_t)(uintptr_t)vmc_z5_post_sleep;
    vmc_log("vm %s: the game's loop is ours to pause (its hooks at %p)", VMC_SLUG, (void *)vmc_hooks);
    return 1;
}
#endif

/* the flippers off for the play (the game's own sys_flippers_off), back on after it if they were */
static void vmc_freeze_begin(void)
{
    vmc_flips_were_on = vmc_sysv && vmc_sysv[VMC_Z5_FLIPS];
    vmc_flips_off();
}

static void vmc_freeze_end(void)
{
    if (vmc_flips_were_on) vmc_flips_on();
}

#else
/* the 6809 remakes (emumm): the Williams ROM's RAM, CGC's switch reads */

static int vmc_players(void)
{
    int n = vmc_ram ? vmc_ram[VMC_RAM_PLAYERS] : 0;
    return n >= 1 && n <= VMC_MAX_PLAYERS ? n : 0;
}

static int vmc_in_game(void) { return vmc_players() != 0; }

static int vmc_player_up(void)
{
    int up = vmc_ram ? vmc_ram[VMC_RAM_UP] : 1, n = vmc_ram ? vmc_ram[VMC_RAM_PLAYERS] : 1;
    return up >= 1 && up <= n ? up : 1;
}

/* add `points` to the player's score: the ROM's own BCD, most significant byte first, VMC_SCORE_BYTES of it from
 * VMC_RAM_SCORE + VMC_SCORE_STRIDE a player (a carry out of the top byte - a score past ten billion - is dropped) */
static void vmc_pay(uint64_t points, int player)
{
    uint8_t *s;
    int i, carry = 0;
    if (!vmc_ram) return;
    s = vmc_ram + VMC_RAM_SCORE + (player - 1) * VMC_SCORE_STRIDE;
    for (i = VMC_SCORE_BYTES - 1; i >= 0; i--) {
        int lo = (s[i] & 0x0f) + (int)(points % 10) + carry, hi;
        points /= 10;
        carry = lo / 10; lo %= 10;
        hi = (s[i] >> 4) + (int)(points % 10) + carry;
        points /= 10;
        carry = hi / 10; hi %= 10;
        s[i] = (uint8_t)(hi << 4 | lo);
    }
}

/* ------------------------------------------------------------------ the buttons -- */

static int vmc_sys(int bank, int bit) { return vmc_get_sys ? vmc_get_sys(bank, bit) != 0 : 0; }

static uint32_t vmc_buttons(void)
{
    uint32_t in = 0;
    if (vmc_sys(VMC_LEFT_BANK, VMC_LEFT_BIT)) in |= VM_IN_LEFT;
    if (vmc_sys(VMC_RIGHT_BANK, VMC_RIGHT_BIT)) in |= VM_IN_RIGHT;
    if (vmc_get_pf && vmc_get_pf(VMC_ACTION_SW)) in |= VM_IN_ACTION;
    return in;
}

/* a ball in the hold: its switch closed, or an opto's beam broken (an opto's bit is set while its beam is clear: the
 * program's switch state, as the board gives it) */
static int vmc_in_hold(void) { return vmc_get_pf && ((vmc_get_pf(VMC_HOLD_SW) != 0) != (VMC_HOLD_OPTO != 0)); }

static int vmc_game_lit(void) { return VMC_RAM_LIT && vmc_ram && (vmc_ram[VMC_RAM_LIT] & VMC_LIT_MASK); }

static void vmc_put_out(void)
{
    if (!vmc_game_lit()) return;
    vmc_ram[VMC_RAM_LIT] &= (uint8_t)~VMC_LIT_MASK;         /* the game's own video mode is ours now */
    vmc_log("vm %s: the game's own video mode put out", VMC_SLUG);
}

static int vmc_outside(void) { return (vmc_menu_active && vmc_menu_active()) || (vmc_spi_errors && vmc_spi_errors()); }

/* the freeze is CGC's own (vmc_need_override, below): nothing to take or give back here */
static int vmc_take_freeze(void) { return 1; }
static void vmc_freeze_begin(void) { }
static void vmc_freeze_end(void) { }
#endif

/* the clip the engine waits on: no clips on a dots panel, so its card stands VMC_NO_FILE_CLIP_STEPS (the app's
 * player does the same for a clip with no file) */
static uint32_t vmc_clip_bit(void)
{
    if (vmc_clip < 0) return 0;
    return vmc_e.step_no - vmc_clip_step >= VMC_NO_FILE_CLIP_STEPS ? VM_IN_CLIP_DONE : 0;
}

static void vmc_events(void)
{
    int32_t k;
    for (k = 0; k < vmc_e.nevents; k++) {
        const vm_event *ev = &vmc_e.events[k];
        if (ev->type == VM_EV_CLIP_START) { vmc_clip = ev->a; vmc_clip_step = vmc_e.step_no; }
        else if (ev->type == VM_EV_CLIP_STOP) vmc_clip = -1;
    }
}

/* ------------------------------------------------------------------ a play -- */

/* a file of the proof's: /tmp/pad_vm/<slug><ext> */
static const char *vmc_file(const char *ext)
{
    static char path[160];
    snprintf(path, sizeof path, VMC_DIR "/%s%s", VMC_SLUG, ext);
    return path;
}

static void vmc_read_replay(void)
{
    FILE *f;
    vmc_replay = 0; vmc_nrec = 0; vmc_nhold = 0; vmc_held = 0;
    if (vmc_exists(vmc_file(".replay")) && (f = fopen(vmc_file(".inputs"), "rb"))) {
        vmc_nrec = fread(vmc_rec, 1, sizeof vmc_rec, f);
        fclose(f);
        vmc_replay = 1;
    }
    if ((f = fopen(vmc_file(".holds"), "r"))) {
        unsigned long s;
        while (vmc_nhold < VMC_HOLDS_MAX && fscanf(f, "%lu", &s) == 1) vmc_hold[vmc_nhold++] = s;
        fclose(f);
    }
    unlink(vmc_file(".go"));
}

static void vmc_start(const char *why)
{
    vmc_put_out();
    vmc_freeze_begin();
    vmc_read_replay();
    vm_start(&vmc_e, VMC_SEED, 0);
    vm_pays_begin(&vmc_py, &vmc_pt, 1, 0, vmc_e.doc.sps);
    vmc_clip = -1; vmc_steps = 0;
    vmc_t0 = vmc_ms();
    vmc_on = 1;
    pad_vm_playing = 1;
    vmc_log("vm %s: START (%s) player %d of %d%s", VMC_SLUG, why, vmc_player_up(), vmc_players(),
            vmc_replay ? ", buttons from the replay" : "");
}

static void vmc_end(const char *why, int pay)
{
    uint64_t paid = 0;
    vmc_on = 0;
    pad_vm_playing = 0;
    vmc_tot_at = 0;
    vmc_freeze_end();
    if (pay && vmc_py.points > 0) {
        paid = (uint64_t)vmc_py.points;
        vmc_pay(paid, vmc_player_up());
    }
    vmc_log("vm %s: END steps=%lu hash=%016llx outcome=%d score=%d paid=%llu (%s)", VMC_SLUG, (unsigned long)vmc_e.step_no,
            (unsigned long long)vmc_e.hash, vmc_e.outcome, vmc_e.score, (unsigned long long)paid, why);
    if (pay && (vmc_py.add_a_balls || vmc_py.extra_balls || vmc_py.jackpots))
        vmc_log("vm %s: earned %d add-a-ball(s), %d extra ball(s), %d jackpot(s): not given on this remake yet", VMC_SLUG,
                vmc_py.add_a_balls, vmc_py.extra_balls, vmc_py.jackpots);
}

static int vmc_holding(void)
{
    int i;
    for (i = 0; i < vmc_nhold; i++)
        if (vmc_hold[i] == vmc_steps) {
            if (!vmc_held) { vmc_held = 1; vmc_log("vm %s: held at step %lu", VMC_SLUG, vmc_steps); }
            if (!vmc_exists(vmc_file(".go"))) return 1;
            unlink(vmc_file(".go"));
            vmc_hold[i] = (unsigned long)-1;
            vmc_held = 0;
            vmc_t0 = vmc_ms() - vmc_steps * 1000ul / 60ul;
            return 0;
        }
    return 0;
}

/* once a frame: start, step, end */
static void vmc_frame(void)
{
    unsigned long now = vmc_ms(), due;
    int k, more = 1;
    if (!vmc_ready) return;
    if (!vmc_take_freeze()) return;
    if (!vmc_on) {
        int in_game = vmc_in_game(), in_hold = vmc_in_hold(), settled;
        if (!in_hold) vmc_hold_since = 0;
        else if (!vmc_hold_since) vmc_hold_since = now ? now : 1;
        settled = in_game && in_hold && vmc_hold_since && now - vmc_hold_since >= VMC_HOLD_SETTLE_MS;
        if (!in_game) memset(vmc_count, 0, sizeof vmc_count);     /* a new game counts from nothing */
        if (vmc_exists(VMC_DIR "/start")) {
            unlink(VMC_DIR "/start");
            if (in_game) vmc_start("start now");
            else vmc_log("vm %s: start now asked out of a game: not started", VMC_SLUG);
        } else if (VMC_LIGHT_EVERY && settled && !vmc_settled) {
            /* a title with no video mode of its own to take over: every VMC_LIGHT_EVERYth ball the player puts in
             * the hold starts one (counted a player, from the game's start) */
            int up = vmc_player_up();
            vmc_count[up]++;
            vmc_log("vm %s: player %d's ball %u in the %s", VMC_SLUG, up, vmc_count[up], VMC_HOLD_NAME);
            if (vmc_count[up] % (VMC_LIGHT_EVERY ? VMC_LIGHT_EVERY : 1) == 0 && !vmc_outside()) vmc_start("its ball in the hold, the lit one");
        } else if (!VMC_LIGHT_EVERY && settled && vmc_game_lit() && !vmc_outside())
            vmc_start("the game's video mode, the ball in its hold");
        vmc_settled = settled;
        if (!vmc_on) return;
    }
    /* an end from outside while the total is up: the play was over, so it pays what the total showed (in a game) */
    if (vmc_outside()) { vmc_end("CGC's menu came up", vmc_tot_at != 0); return; }
    if (!vmc_in_game()) { vmc_end("the game is over", 0); return; }
    if (vmc_tot_at) {                                  /* PAD-1849: its total on its last dots, then it pays */
        if (now - vmc_tot_at >= VMT_MS) { vmc_end(vmc_tot_word, 1); return; }
        vm_dots_render(&vmc_e, vmc_pics, VMD_MAX_PICS, &vmc_cfg, vmc_dots);
        vmt_dots(vmc_dots, vmc_py.points > 0 ? (long long)vmc_py.points : 0, vmt_alpha256(now - vmc_tot_at), 0, 0);
        return;
    }
    due = (now - vmc_t0) * 60ul / 1000ul;
    for (k = 0; k < VMC_STEPS_PER_FRAME && vmc_steps < due && more; k++) {
        uint32_t in;
        if (vmc_holding()) break;
        if (vmc_replay) {
            if (vmc_steps >= vmc_nrec) { vmc_end("out of replayed buttons", 0); return; }
            in = vmc_rec[vmc_steps];
        } else
            in = vmc_buttons() | vmc_clip_bit();
        more = vm_step(&vmc_e, in);
        vm_pays_step(&vmc_py, &vmc_pt, &vmc_e);
        vmc_steps++;
        vmc_events();
    }
    if (vmc_steps + VMC_STEPS_PER_FRAME < due && !vmc_held) vmc_t0 = now - vmc_steps * 1000ul / 60ul;
    vm_dots_render(&vmc_e, vmc_pics, VMD_MAX_PICS, &vmc_cfg, vmc_dots);
    if (!more) {                                     /* PAD-1849: its total first */
        vmc_tot_word = vmc_e.outcome == 1 ? "won" : "lost";
        vmc_tot_at = now ? now : 1;
        vmt_dots(vmc_dots, vmc_py.points > 0 ? (long long)vmc_py.points : 0, 0, 0, 0);
        vmc_log("vm %s: the play is over (%s): its total, %lld points, stays on its last dots for %u ms", VMC_SLUG,
                vmc_tot_word, vmc_py.points > 0 ? (long long)vmc_py.points : 0LL, VMT_MS);
    }
}

/* ------------------------------------------------------------------ drawing on the LCD -- */

/* the dots over the DMD's place: VMC_DMD_PITCH px a dot from (VMC_DMD_X, VMC_DMD_Y), round lamps on black, RGB565.
 * A lamp is the remake's own: VMC_DMD_CELL px (= the pitch on the 128 x 32 panels; 5 on Cactus Canyon's 256 x 64, where
 * each dot lights the 2 x 2 lamps it covers). */
static void vmc_paint(uint8_t *fb, uint32_t pitch, uint32_t w, uint32_t h)
{
    static uint8_t mask[VMC_DMD_PITCH][VMC_DMD_PITCH];
    static int made;
    int r, c, y, x;
    if (!made) {   /* a round lamp, its edge softened: coverage of each pixel of the cell, 4 x 4 samples */
        int R2 = (VMC_DMD_CELL * VMC_DMD_CELL * 16 * 16 * 19) / 100;     /* radius 0.436 of the cell, squared, x 16^2 x 4 */
        for (y = 0; y < VMC_DMD_PITCH; y++)
            for (x = 0; x < VMC_DMD_PITCH; x++) {
                int n = 0, sy, sx, cy = y % VMC_DMD_CELL, cx = x % VMC_DMD_CELL;
                for (sy = 0; sy < 4; sy++)
                    for (sx = 0; sx < 4; sx++) {
                        int dy = (cy * 4 + sy) * 2 + 1 - VMC_DMD_CELL * 4, dx = (cx * 4 + sx) * 2 + 1 - VMC_DMD_CELL * 4;
                        if (dx * dx * 4 + dy * dy * 4 <= R2) n++;
                    }
                mask[y][x] = (uint8_t)(n * 255 / 16);
            }
        made = 1;
    }
    if ((uint32_t)(VMC_DMD_X + VMD_W * VMC_DMD_PITCH) > w || (uint32_t)(VMC_DMD_Y + VMD_H * VMC_DMD_PITCH) > h) return;
    for (r = 0; r < VMD_H; r++)
        for (c = 0; c < VMD_W; c++) {
            const uint8_t *d = vmc_dots + (r * VMD_W + c) * 3;
            for (y = 0; y < VMC_DMD_PITCH; y++) {
                if (VMC_DMD_Y + r * VMC_DMD_PITCH + y < 0) continue;   /* a panel that starts above the screen's top */
                uint16_t *row = (uint16_t *)(fb + (size_t)(VMC_DMD_Y + r * VMC_DMD_PITCH + y) * pitch) + VMC_DMD_X + c * VMC_DMD_PITCH;
                for (x = 0; x < VMC_DMD_PITCH; x++) {
                    unsigned m = mask[y][x], R = d[0] * m / 255, G = d[1] * m / 255, B = d[2] * m / 255;
                    row[x] = (uint16_t)((R >> 3) << 11 | (G >> 2) << 5 | (B >> 3));
                }
            }
        }
}

#if VMC_ENGINE_Z5_A64
/* pp's list of its three pictures (drm_flip): conns is a field of it, at +0xcc; a picture is 40 bytes from +0x10, its
 * memory at +0x18 and libdrm's number for it at +0x20 */
static void vmc_ped_frame_paint(uint32_t fb, const uint32_t *conns)
{
    const uint8_t *dev = (const uint8_t *)conns - 0xcc;
    int i;
    for (i = 0; conns && i < 3; i++) {
        const uint8_t *b = dev + 0x10 + 40 * i;
        uint8_t *p = vmc_buffer(i);
        if (p && *(const uint32_t *)(b + 0x20) == fb && *(uint8_t *const *)(b + 0x18) == p) {
            vmc_paint(p, VMC_FB_W * 2, VMC_FB_W, VMC_FB_H);
            return;
        }
    }
}

void vmc_ped_frame(uint32_t fb, const uint32_t *conns)
{
    if (!vmc_ready) return;
    vmc_frame();
    if (vmc_on) vmc_ped_frame_paint(fb, conns);
}
#else
static uint8_t *vmc_fb_ptr(uint32_t fb_id, uint32_t *pitch, uint32_t *w, uint32_t *h)
{
    int i, j, k;
    for (i = 0; i < vmc_nfbs; i++) {
        if (vmc_fbs[i].id != fb_id) continue;
        for (j = 0; j < vmc_nmaps; j++) {
            if (vmc_maps[j].handle != vmc_fbs[i].handle) continue;
            for (k = 0; k < vmc_nmmaps; k++)
                if (vmc_mmaps[k].offset == vmc_maps[j].offset) {
                    *pitch = vmc_fbs[i].pitch; *w = vmc_fbs[i].w; *h = vmc_fbs[i].h;
                    return vmc_mmaps[k].p;
                }
        }
    }
    return NULL;
}

/* ------------------------------------------------------------------ libdrm and libc, wrapped -- */

#define VMC_MAP_DUMB 0xC01064B3u        /* DRM_IOCTL_MODE_MAP_DUMB: { u32 handle, pad; u64 offset } */

static void vmc_note_map(unsigned long req, void *arg)
{
    if ((uint32_t)req == VMC_MAP_DUMB && arg && vmc_nmaps < VMC_BUFS) {
        const uint32_t *a = (const uint32_t *)arg;
        uint64_t off;
        memcpy(&off, a + 2, 8);
        vmc_maps[vmc_nmaps].handle = a[0]; vmc_maps[vmc_nmaps].offset = off; vmc_nmaps++;
    }
}

int open(const char *path, int flags, ...)
{
    static int (*real)(const char *, int, ...);
    va_list ap;
    int mode, fd;
    if (!real) real = (int (*)(const char *, int, ...))dlsym(RTLD_NEXT, "open");
    va_start(ap, flags);
    mode = va_arg(ap, int);
    va_end(ap);
    fd = real(path, flags, mode);
    if (fd >= 0 && path && !strcmp(path, "/dev/dri/card0")) vmc_drm_fd = fd;
    return fd;
}

int ioctl(int fd, unsigned long req, ...)
{
    static int (*real)(int, unsigned long, ...);
    va_list ap;
    void *arg;
    int rc;
    if (!real) real = (int (*)(int, unsigned long, ...))dlsym(RTLD_NEXT, "ioctl");
    va_start(ap, req);
    arg = va_arg(ap, void *);
    va_end(ap);
    rc = real(fd, req, arg);
    if (rc == 0 && fd == vmc_drm_fd) vmc_note_map(req, arg);
    return rc;
}

int drmIoctl(int fd, unsigned long req, void *arg)
{
    static int (*real)(int, unsigned long, void *);
    int rc;
    if (!real) real = (int (*)(int, unsigned long, void *))dlsym(RTLD_NEXT, "drmIoctl");
    rc = real ? real(fd, req, arg) : -1;
    if (rc == 0) vmc_note_map(req, arg);
    return rc;
}

void *mmap(void *addr, size_t len, int prot, int flags, int fd, off_t off)
{
    static void *(*real)(void *, size_t, int, int, int, off_t);
    void *p;
    if (!real) real = (void *(*)(void *, size_t, int, int, int, off_t))dlsym(RTLD_NEXT, "mmap");
    p = real(addr, len, prot, flags, fd, off);
    if (p != MAP_FAILED && fd >= 0 && fd == vmc_drm_fd && vmc_nmmaps < VMC_BUFS) {
        vmc_mmaps[vmc_nmmaps].offset = (uint64_t)(uint32_t)off; vmc_mmaps[vmc_nmmaps].p = (uint8_t *)p; vmc_nmmaps++;
    }
    return p;
}

int drmModeAddFB(int fd, uint32_t w, uint32_t h, uint8_t depth, uint8_t bpp, uint32_t pitch, uint32_t bo, uint32_t *id)
{
    static int (*real)(int, uint32_t, uint32_t, uint8_t, uint8_t, uint32_t, uint32_t, uint32_t *);
    int rc;
    if (!real) real = (int (*)(int, uint32_t, uint32_t, uint8_t, uint8_t, uint32_t, uint32_t, uint32_t *))dlsym(RTLD_NEXT, "drmModeAddFB");
    rc = real ? real(fd, w, h, depth, bpp, pitch, bo, id) : -1;
    if (rc == 0 && id && bpp == 16 && vmc_nfbs < VMC_BUFS) {
        vmc_fbs[vmc_nfbs].id = *id; vmc_fbs[vmc_nfbs].handle = bo; vmc_fbs[vmc_nfbs].pitch = pitch;
        vmc_fbs[vmc_nfbs].w = w; vmc_fbs[vmc_nfbs].h = h; vmc_nfbs++;
    }
    return rc;
}

int drmModeSetCrtc(int fd, uint32_t crtc, uint32_t fb, uint32_t x, uint32_t y, uint32_t *conns, int n, void *mode)
{
    static int (*real)(int, uint32_t, uint32_t, uint32_t, uint32_t, uint32_t *, int, void *);
    if (!real) real = (int (*)(int, uint32_t, uint32_t, uint32_t, uint32_t, uint32_t *, int, void *))dlsym(RTLD_NEXT, "drmModeSetCrtc");
    vmc_frame();
    if (vmc_on) {
        uint32_t pitch = 0, w = 0, h = 0;
        uint8_t *p = vmc_fb_ptr(fb, &pitch, &w, &h);
        if (p) vmc_paint(p, pitch, w, h);
    }
    return real ? real(fd, crtc, fb, x, y, conns, n, mode) : -1;
}
#endif

#if !VMC_ENGINE_Z5
/* CGC's own "freeze the game?" (sam_dmd_need_override): its menu or an error screen, and now a video mode */
static int vmc_need_override(void)
{
    return vmc_on || (vmc_spi_errors && vmc_spi_errors()) || (vmc_menu_active && vmc_menu_active());
}
#endif

/* ------------------------------------------------------------------ at load -- */

#if VMC_ENGINE_Z5_A64
#define VMC_NONE 0
#else
#define VMC_NONE                        /* the constructor returns nothing */
#endif

static void vmc_load_set(void)
{
    const uint8_t *b = VMC_SET;
    unsigned n, k;
    if (VMC_SET_LEN < 8 || memcmp(b, "VMDS", 4)) return;
    n = (unsigned)(b[6] | b[7] << 8);
    for (k = 0; k < n; k++) {
        const uint8_t *r = b + 8 + 12 * k;
        unsigned atlas = (unsigned)(r[0] | r[1] << 8);
        uint32_t off = (uint32_t)r[8] | (uint32_t)r[9] << 8 | (uint32_t)r[10] << 16 | (uint32_t)r[11] << 24;
        if (atlas >= VMD_MAX_PICS) continue;
        vmc_pics[atlas].px = b + 8 + 12 * n + off;
        vmc_pics[atlas].w = r[2] | r[3] << 8;
        vmc_pics[atlas].h = r[4] | r[5] << 8;
    }
}

/* the program's names this title needs; 0 when one is missing (another program, another version) */
static int vmc_glue(void)
{
#if VMC_ENGINE_Z5
    vmc_spi_errors = (vmc_int_fn)(uintptr_t)vmc_sym("z5_spi_need_show_errors");
    vmc_menu_active = (vmc_int_fn)(uintptr_t)vmc_sym("z5_need_override");
    vmc_sw_get = (vmc_pf_fn)(uintptr_t)vmc_sym("z5_sw_get");
#if VMC_ENGINE_Z5_A64
    vmc_swmap_fn = (vmc_pf_fn)vmc_sym("z5_io_map_input_wms_to_z5");
    vmc_flip_get = (vmc_pf_fn)vmc_sym("sys_switch_active_test");
    vmc_buffer = (vmc_buf_fn)vmc_sym("drm_get_buffer");
    vmc_z5 = (uint8_t *)vmc_sym("z5");
    vmc_nvram_read = (vmc_nvr_fn)vmc_sym("z5_nvram_read");
    vmc_zero_cross = (vmc_void_fn)vmc_sym("z5_asic_fake_zero_cross");
#else
    vmc_swmap = (int32_t *)(uintptr_t)vmc_sym("z5_sw_wms_to_cgc_map");
    vmc_nvram_read = (vmc_nvr_fn)(uintptr_t)vmc_sym("nvram_read");
    vmc_zero_cross = (vmc_void_fn)(uintptr_t)vmc_sym("cgc_asic_fake_zero_cross");
#endif
    vmc_scores = (vmc_ptr_fn)(uintptr_t)vmc_sym("NVP_get_scores");
    vmc_flips_off = (vmc_void_fn)(uintptr_t)vmc_sym("sys_flippers_off");
    vmc_flips_on = (vmc_void_fn)(uintptr_t)vmc_sym("sys_flippers_on");
    vmc_irq = (vmc_void_fn)(uintptr_t)vmc_sym("sys_irq_handler");
    vmc_sysv = (uint8_t *)(uintptr_t)vmc_sym("sys");
    vmc_sw_edges[0] = (uint8_t *)(uintptr_t)vmc_sym("sw_1_hit");
    vmc_sw_edges[1] = (uint8_t *)(uintptr_t)vmc_sym("sw_valid_hit");
    vmc_sw_edges[2] = (uint8_t *)(uintptr_t)vmc_sym("sw_return");
#if VMC_ENGINE_Z5_A64
    vmc_loop_fn_at = vmc_sym("game_gameloop");
    vmc_flip_fn_at = vmc_sym("game_gameloop_post_flip");
    vmc_sleep_fn_at = vmc_sym("game_gameloop_post_sleep");
    if (!vmc_swmap_fn || !vmc_flip_get || !vmc_buffer || !vmc_z5) return 0;     /* and it has no page of SPI errors */
#else
    vmc_loop_fn_at = vmc_sym("game_gameloop") | 1;
    vmc_flip_fn_at = vmc_sym("game_gameloop_post_flip") | 1;
    vmc_sleep_fn_at = vmc_sym("game_gameloop_post_sleep") | 1;
    if (!vmc_swmap || !vmc_spi_errors) return 0;
#endif
    return vmc_menu_active && vmc_sw_get && vmc_nvram_read && vmc_scores && vmc_flips_off &&
           vmc_flips_on && vmc_irq && vmc_zero_cross && vmc_sysv && vmc_sw_edges[0] && vmc_sw_edges[1] &&
           vmc_sw_edges[2] && vmc_loop_fn_at > 1 && vmc_flip_fn_at > 1 &&
           vmc_sleep_fn_at > 1;
#else
    vmc_spi_errors = (vmc_int_fn)(uintptr_t)vmc_sym("sam_spi_need_show_errors");
    vmc_menu_active = (vmc_int_fn)(uintptr_t)vmc_sym("sam_menu_active");
    vmc_get_sys = (vmc_sys_fn)(uintptr_t)vmc_sym("emu_getSys_Sw");
    vmc_get_pf = (vmc_pf_fn)(uintptr_t)vmc_sym("emu_getPF_Sw");
    vmc_ram = (uint8_t *)(uintptr_t)vmc_sym("CPU1Memory");
    return vmc_sym("sam_dmd_need_override") && vmc_spi_errors && vmc_menu_active && vmc_get_sys && vmc_get_pf && vmc_ram;
#endif
}

#if !VMC_ENGINE_Z5_A64   /* the counts and records are laid out for the Chicago Gaming programs */
/* ------------------------------------------------------------------ PAD-1796: health counts, crash records --
 * The machine's own program, every start: switch edges and coil fires counted (padvm_health.h, shared with the other
 * makers' runtimes) and written every 60 s to pad_health.log in the game's own folder (the program's: it outlives a
 * reboot, unlike /tmp), a crash's record to pad_crash.log beside it.  A thread reads what the game reads once a
 * millisecond - switches: the matrix 11..88, the coin door D1..D8 as 1..8, the flipper buttons F1..F8 as 91..98;
 * coils: WPC solenoids 1..32 - and counts the changes.  A coil's fire starts when it comes on after resting 50 ms
 * (PWM's short gaps are one fire) and is a hold once it has stayed on 250 ms.  Switches count from 10 s after the
 * start: before that the program and the board set the switches up, which is no play.  It runs whatever the video
 * mode does: from the program check on, before the mode's own names are looked up. */
#include <pthread.h>
#ifndef __USE_GNU
/* dladdr is glibc's (2.13 has it), but its header shows it only under _GNU_SOURCE, which today's headers would also
 * turn sscanf into __isoc23_sscanf, a name the machine's glibc lacks: its fixed layout, declared here */
typedef struct { const char *dli_fname; void *dli_fbase; const char *dli_sname; void *dli_saddr; } Dl_info;
extern int dladdr(const void *addr, Dl_info *info);
#endif
#define say vmc_log
static double now_s(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts.tv_sec + ts.tv_nsec / 1e9;
}
#include "padvm_health.h"
#undef say
#define VMC_PH_REST_MS 50
#define VMC_PH_HOLD_MS 250
#define VMC_PH_SETTLE_S 10
#define VMC_PH_NSOL 32
typedef int (*vmc_ph_get_fn)(int);
static vmc_ph_get_fn vmc_ph_sol_get;
#if VMC_ENGINE_Z5
static vmc_pf_fn vmc_ph_sw_get;
static int32_t *vmc_ph_swmap, *vmc_ph_solmap, *vmc_ph_flashmap;
static vmc_ph_get_fn vmc_ph_flash_get;
static uint8_t *vmc_ph_z5io;            /* g_z5io: 196-byte switch entries, flags at +0x2e (0x20 an opto) */
/* the maps are built at power-up: entries filled with -1, then the wired ones; 0xf0 is never a WPC input */
static int vmc_ph_ready(void) { return vmc_ph_swmap && vmc_ph_solmap && vmc_ph_flashmap && vmc_ph_swmap[0xf0] == -1; }
static int vmc_ph_in(int linear)
{
    int c = vmc_ph_swmap[linear];
    /* z5_sw_get reads an opto inverted (1 = beam clear): count what the game's WPC layer calls active,
     * a ball on the trough opto, as the machine's own switch test shows it */
    return c >= 0 && c <= 0x60 && ((vmc_ph_sw_get(c) == 1) ^ !!(vmc_ph_z5io[c * 196 + 0x2e] & 0x20));
}
static int vmc_ph_swv(int id)
{
    if (id >= 11 && id <= 88) return vmc_ph_in((id / 10 - 1) * 8 + (id % 10 - 1) + 9);
    if (id >= 1 && id <= 8) return vmc_ph_in(id);
    return vmc_ph_in(0x81 + id - 91);
}
static int vmc_ph_solv(int n)
{
    int c = vmc_ph_solmap[n];
    if (c >= 0 && c < 0x18 && vmc_ph_sol_get) return vmc_ph_sol_get(c) != 0;
    c = vmc_ph_flashmap[n];
    if (c >= 0 && c < 0x20 && vmc_ph_flash_get) return vmc_ph_flash_get(c) != 0;
    return 0;
}
#else
static vmc_sys_fn vmc_ph_sys_get;
static vmc_pf_fn vmc_ph_pf_get;
static uint8_t *vmc_ph_wpc;            /* the WPC state block, for a build without wms_sol_get (AFM) */
static int vmc_ph_ready(void) { return vmc_ph_pf_get && vmc_ph_sys_get && (vmc_ph_sol_get || vmc_ph_wpc); }
static int vmc_ph_swv(int id)
{
    if (id >= 11 && id <= 88) return vmc_ph_pf_get(id) != 0;
    if (id >= 1 && id <= 8) return vmc_ph_sys_get(0, id - 1) != 0;
    return vmc_ph_sys_get(1, id - 91) != 0;
}
static int vmc_ph_solv(int n)
{
    if (vmc_ph_sol_get) return vmc_ph_sol_get(n) != 0;
    return (vmc_ph_wpc[9 + ((n - 1) >> 3)] >> ((n - 1) & 7)) & 1;
}
static uint32_t vmc_ph_imm16(const uint16_t *h)
{
    return ((h[0] & 0xfu) << 12) | (((h[0] >> 10) & 1u) << 11) | (((h[1] >> 12) & 7u) << 8) | (h[1] & 0xffu);
}
/* emu_getPF_Sw loads the block's address with a Thumb-2 movw/movt pair (not the /10 constant it also loads) */
static uint8_t *vmc_ph_find_wpc(void)
{
    uint32_t f = vmc_sym("emu_getPF_Sw"), lo[16] = { 0 }, have = 0;
    const uint16_t *h;
    int i;
    if (!(f & 1)) return NULL;
    h = (const uint16_t *)(uintptr_t)(f & ~1u);
    for (i = 0; i < 40; i++) {
        uint16_t op = h[i] & 0xfbf0;
        int rd = (h[i + 1] >> 8) & 0xf;
        if (op == 0xf240) { lo[rd] = vmc_ph_imm16(h + i); have |= 1u << rd; i++; }
        else if (op == 0xf2c0 && (have & (1u << rd))) {
            uint32_t a = (vmc_ph_imm16(h + i) << 16) | lo[rd];
            if (a > 0x10000 && a < 0x08000000) return (uint8_t *)(uintptr_t)a;
            i++;
        }
    }
    return NULL;
}
#endif
static const int vmc_ph_ids[] = { 1, 2, 3, 4, 5, 6, 7, 8, 91, 92, 93, 94, 95, 96, 97, 98,
    11, 12, 13, 14, 15, 16, 17, 18, 21, 22, 23, 24, 25, 26, 27, 28, 31, 32, 33, 34, 35, 36, 37, 38,
    41, 42, 43, 44, 45, 46, 47, 48, 51, 52, 53, 54, 55, 56, 57, 58, 61, 62, 63, 64, 65, 66, 67, 68,
    71, 72, 73, 74, 75, 76, 77, 78, 81, 82, 83, 84, 85, 86, 87, 88 };
#define VMC_PH_NIDS ((int)(sizeof vmc_ph_ids / sizeof vmc_ph_ids[0]))

static void *vmc_ph_thread(void *u)
{
    static unsigned char lv[PH_NSW], on[VMC_PH_NSOL + 1], held[VMC_PH_NSOL + 1];
    static double off_at[VMC_PH_NSOL + 1], fire_at[VMC_PH_NSOL + 1];
    struct timespec ms = { 0, 1000000 };
    int primed = 0, k;
    (void)u;
    for (;;) {
        nanosleep(&ms, NULL);
        if (!vmc_ph_ready()) continue;
        double t = now_s();
        int sw_ch = 0, sol_ch = 0, promote = 0;
        unsigned char sv[VMC_PH_NIDS], cv[VMC_PH_NSOL + 1];
        for (k = 0; k < VMC_PH_NIDS; k++) { sv[k] = (unsigned char)vmc_ph_swv(vmc_ph_ids[k]); sw_ch |= sv[k] != lv[vmc_ph_ids[k]]; }
        for (k = 1; k <= VMC_PH_NSOL; k++) { cv[k] = (unsigned char)vmc_ph_solv(k); sol_ch |= cv[k] != on[k]; }
        if (!primed || (sw_ch && ph_up() < VMC_PH_SETTLE_S)) {
            /* the switches at rest: what they read when we first look, and while the program starts up */
            pthread_mutex_lock(&ph_mx);
            for (k = 0; k < VMC_PH_NIDS; k++) {
                lv[vmc_ph_ids[k]] = sv[k];
                ph_seen[vmc_ph_ids[k]] = 1;
                ph_lv[vmc_ph_ids[k]] = sv[k];
            }
            pthread_mutex_unlock(&ph_mx);
            sw_ch = 0;
        }
        if (!primed) {                  /* the coils at rest when we first look: no fires */
            for (k = 1; k <= VMC_PH_NSOL; k++) { on[k] = cv[k]; off_at[k] = t; }
            primed = 1;
            continue;
        }
        for (k = 1; k <= VMC_PH_NSOL; k++)
            if (on[k] && !held[k] && fire_at[k] > 0 && (t - fire_at[k]) * 1000 >= VMC_PH_HOLD_MS) promote = 1;
        if (!sw_ch && !sol_ch && !promote) continue;
        pthread_mutex_lock(&ph_mx);
        for (k = 0; k < VMC_PH_NIDS; k++)
            if (sv[k] != lv[vmc_ph_ids[k]]) { lv[vmc_ph_ids[k]] = sv[k]; ph_switch(vmc_ph_ids[k], sv[k]); }
        for (k = 1; k <= VMC_PH_NSOL; k++) {
            if (cv[k] && !on[k] && (t - off_at[k]) * 1000 >= VMC_PH_REST_MS) {
                ph_pulses[k]++;
                ph_fire_total++;
                ph_drv_t[k] = ph_up();
                fire_at[k] = t;
                held[k] = 0;
            }
            if (!cv[k] && on[k]) off_at[k] = t;
            on[k] = cv[k];
            if (on[k] && !held[k] && fire_at[k] > 0 && (t - fire_at[k]) * 1000 >= VMC_PH_HOLD_MS) {
                held[k] = 1;                    /* still on: a hold, not a pulse */
                if (ph_pulses[k]) ph_pulses[k]--;
                ph_holds[k]++;
            }
        }
        pthread_mutex_unlock(&ph_mx);
    }
    return NULL;
}

static void vmc_health(const char *exe)
{
    char dir[256];
    const char *slash = strrchr(exe, '/');
    pthread_t th;
    int ok;
    if (!slash) return;
    snprintf(dir, sizeof dir, "%.*s", (int)(slash - exe), exe);
#if VMC_ENGINE_Z5
    vmc_ph_sw_get = (vmc_pf_fn)(uintptr_t)vmc_sym("z5_sw_get");
    vmc_ph_swmap = (int32_t *)(uintptr_t)vmc_sym("z5_sw_wms_to_cgc_map");
    vmc_ph_solmap = (int32_t *)(uintptr_t)vmc_sym("z5_sol_wms_to_cgc_map");
    vmc_ph_flashmap = (int32_t *)(uintptr_t)vmc_sym("z5_flash_wms_to_cgc_map");
    vmc_ph_sol_get = (vmc_ph_get_fn)(uintptr_t)vmc_sym("z5_sol_get_logical");
    vmc_ph_flash_get = (vmc_ph_get_fn)(uintptr_t)vmc_sym("z5_flash_get");
    vmc_ph_z5io = (uint8_t *)(uintptr_t)vmc_sym("g_z5io");
    ok = vmc_ph_sw_get && vmc_ph_swmap && vmc_ph_solmap && vmc_ph_flashmap && vmc_ph_z5io;
#else
    vmc_ph_pf_get = (vmc_pf_fn)(uintptr_t)vmc_sym("emu_getPF_Sw");
    vmc_ph_sys_get = (vmc_sys_fn)(uintptr_t)vmc_sym("emu_getSys_Sw");
    vmc_ph_sol_get = (vmc_ph_get_fn)(uintptr_t)vmc_sym("wms_sol_get");
    if (!vmc_ph_sol_get) vmc_ph_wpc = vmc_ph_find_wpc();
    ok = vmc_ph_ready();
#endif
    /* a fault a handler fixed and returned from did not end the game: no crash (the rig's stand-in for the machine's
     * kernel fixes Cactus Canyon's unaligned stores so, every ball start); a signal another program sent stays one */
    ph_handled_ok = 1;
    ph_init(dir);
    if (!ok) { vmc_log("health: the switch or coil names are missing: crash records only"); return; }
    if (pthread_create(&th, NULL, vmc_ph_thread, NULL) == 0) pthread_detach(th);
    vmc_log("health: counting %d switches and %d coils", VMC_PH_NIDS, VMC_PH_NSOL);
}

#endif

#if VMC_ENGINE_Z5_A64
/* the block's parts, each checked to lie in it; the block stays where it is for as long as the program runs */
static int vmc_take_block(const uint8_t *b, size_t len)
{
    const struct vmc_block *k = (const struct vmc_block *)b;
    size_t at = sizeof *k;
    if (len < sizeof *k || memcmp(k->mark, "PVM1", 4) || k->len > len || k->slug[63] || k->title[63] ||
        k->nbands > 1024 || k->npays > 65536 || k->pack_len > len || k->set_len > len) return 0;
#define VMC_PART(var, type, bytes) (var = (type)(b + at), at += ((size_t)(bytes) + 15) & ~(size_t)15)
    VMC_PART(vmc_blk_bands, const int32_t *, k->nbands * 8);
    VMC_PART(vmc_blk_pays, const int32_t *, k->npays * 4);
    VMC_PART(vmc_blk_pack, const uint8_t *, k->pack_len);
    VMC_PART(vmc_blk_set, const uint8_t *, k->set_len);
    if (at > len) return 0;
    vmc_blk = k;
    return 1;
}

int vmc_ped_start(const uint8_t *block, size_t len)
{
    uint32_t k;
    int err;
    if (!vmc_take_block(block, len)) { vmc_log("vm: the video mode in this program cannot be read: it stays off"); return 0; }
#else
__attribute__((constructor)) static void vmc_init(void)
{
    char exe[256];
    ssize_t n = readlink("/proc/self/exe", exe, sizeof exe - 1);
    uint32_t k;
    int err;
    static const int16_t bands[][2] = VMC_PHASE_BANDS;
    if (n <= 0) return;
    exe[n] = 0;
    if (!strstr(exe, VMC_PROGRAM)) return;                  /* the start script's nice, and anything else: nothing */
    vmc_health(exe);                                        /* PAD-1796: whatever the mode does */
#endif
    if (!vmc_glue()) {
        vmc_log("vm %s: this program is not the remake it was built for (a name is missing): the video mode stays off", VMC_SLUG);
        return VMC_NONE;
    }
    err = vm_load(&vmc_e, VMC_PACK, VMC_PACK_LEN);
    if (err) { vmc_log("vm %s: the pack did not load (%d at %d): the video mode stays off", VMC_SLUG, err, vmc_e.err_at); return VMC_NONE; }
    vmc_load_set();
    if (!vm_pays_load(&vmc_pt, VMC_PAYS, VMC_NPAYS)) vm_pays_load(&vmc_pt, 0, 0);
    vm_dots_cfg_init(&vmc_cfg, VMC_BAND_TOP, VMD_COLOUR, 0);
#if VMC_ENGINE_Z5_A64
    for (k = 0; k < vmc_blk->nbands; k++)
        if (vmc_blk_bands[2 * k] >= 0 && vmc_blk_bands[2 * k] < VM_MAX_PHASES)
            vmc_cfg.band_phase[vmc_blk_bands[2 * k]] = vmc_blk_bands[2 * k + 1];
#else
    for (k = 0; k < sizeof bands / sizeof bands[0]; k++)
        if (bands[k][0] >= 0 && bands[k][0] < VM_MAX_PHASES) vmc_cfg.band_phase[bands[k][0]] = bands[k][1];
#endif
#if !VMC_ENGINE_Z5
    if (!vmc_patch(vmc_sym("sam_dmd_need_override"), (void *)vmc_need_override)) {
        vmc_log("vm %s: could not take CGC's freeze: off", VMC_SLUG);
        return;
    }
#endif
    vmc_ready = 1;
    vmc_log("vm %s: ready on %s - %s, %u bytes of pack, %u bytes of dots pictures", VMC_SLUG, VMC_GAME, VMC_TITLE,
            (unsigned)VMC_PACK_LEN, (unsigned)VMC_SET_LEN);
#if VMC_ENGINE_Z5_A64
    return 1;
#endif
}

#endif
