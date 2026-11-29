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
 * The remake's program (emumm) is a WPC-95 emulator: a 6809 running the Williams ROM, CGC's LCD, menus and sound on top,
 * one thread. Everything here happens on that thread, at the two places the program already calls:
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
static int vmc_ready, vmc_on;
static unsigned long vmc_t0, vmc_steps, vmc_hold_since;
static int32_t vmc_clip = -1;
static uint32_t vmc_clip_step;
static vm_pay_table vmc_pt;          /* PAD-1668: the document's pays, compiled */
static vm_pays vmc_py;
/* the proof's replay and holds */
static unsigned char vmc_rec[VMC_REPLAY_CAP];
static unsigned long vmc_nrec, vmc_hold[VMC_HOLDS_MAX];
static int vmc_replay, vmc_nhold, vmc_held;

/* the program's own functions and memory, found by name */
typedef int (*vmc_int_fn)(void);
typedef int (*vmc_sys_fn)(int, int);
typedef int (*vmc_pf_fn)(int);
static vmc_int_fn vmc_spi_errors, vmc_menu_active;
static vmc_sys_fn vmc_get_sys;
static vmc_pf_fn vmc_get_pf;
static uint8_t *vmc_ram;                /* CPU1Memory: the 6809's address space */

/* the frame buffers, followed from libdrm's calls */
static int vmc_drm_fd = -1;
static struct { uint32_t handle; uint64_t offset; } vmc_maps[VMC_BUFS];
static struct { uint64_t offset; uint8_t *p; } vmc_mmaps[VMC_BUFS];
static struct { uint32_t id, handle, pitch, w, h; } vmc_fbs[VMC_BUFS];
static int vmc_nmaps, vmc_nmmaps, vmc_nfbs;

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

/* ------------------------------------------------------------------ the game, read and paid -- */

static int vmc_in_game(void)
{
    int n = vmc_ram ? vmc_ram[VMC_RAM_PLAYERS] : 0;
    return n >= 1 && n <= 4;
}

static int vmc_player_up(void)
{
    int up = vmc_ram ? vmc_ram[VMC_RAM_UP] : 1, n = vmc_ram ? vmc_ram[VMC_RAM_PLAYERS] : 1;
    return up >= 1 && up <= n ? up : 1;
}

/* add `points` to the player's score: the ROM's own 5 BCD bytes, most significant first */
static void vmc_pay(uint64_t points, int player)
{
    uint8_t *s = vmc_ram + VMC_RAM_SCORE + (player - 1) * VMC_SCORE_BYTES;
    int i, carry = 0;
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

static void vmc_read_replay(void)
{
    FILE *f;
    vmc_replay = 0; vmc_nrec = 0; vmc_nhold = 0; vmc_held = 0;
    if (vmc_exists(VMC_DIR "/" VMC_SLUG ".replay") && (f = fopen(VMC_DIR "/" VMC_SLUG ".inputs", "rb"))) {
        vmc_nrec = fread(vmc_rec, 1, sizeof vmc_rec, f);
        fclose(f);
        vmc_replay = 1;
    }
    if ((f = fopen(VMC_DIR "/" VMC_SLUG ".holds", "r"))) {
        unsigned long s;
        while (vmc_nhold < VMC_HOLDS_MAX && fscanf(f, "%lu", &s) == 1) vmc_hold[vmc_nhold++] = s;
        fclose(f);
    }
    unlink(VMC_DIR "/" VMC_SLUG ".go");
}

static void vmc_start(const char *why)
{
    if (vmc_ram && (vmc_ram[VMC_RAM_LIT] & VMC_LIT_MASK)) {
        vmc_ram[VMC_RAM_LIT] &= (uint8_t)~VMC_LIT_MASK;     /* the game's own video mode is ours now */
        vmc_log("vm %s: the game's own video mode put out", VMC_SLUG);
    }
    vmc_read_replay();
    vm_start(&vmc_e, VMC_SEED, 0);
    vm_pays_begin(&vmc_py, &vmc_pt, 1, 0, vmc_e.doc.sps);
    vmc_clip = -1; vmc_steps = 0;
    vmc_t0 = vmc_ms();
    vmc_on = 1;
    vmc_log("vm %s: START (%s) player %d of %d%s", VMC_SLUG, why, vmc_player_up(), vmc_ram ? vmc_ram[VMC_RAM_PLAYERS] : 0,
            vmc_replay ? ", buttons from the replay" : "");
}

static void vmc_end(const char *why, int pay)
{
    uint64_t paid = 0;
    vmc_on = 0;
    if (pay && vmc_ram && vmc_py.points > 0) {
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
            if (!vmc_exists(VMC_DIR "/" VMC_SLUG ".go")) return 1;
            unlink(VMC_DIR "/" VMC_SLUG ".go");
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
    if (!vmc_on) {
        /* a ball in the hold: its switch closed, or an opto's beam broken (an opto's bit is set while its beam is
         * clear: the program's switch state, as the board gives it) */
        int in_hold = vmc_get_pf && ((vmc_get_pf(VMC_HOLD_SW) != 0) != (VMC_HOLD_OPTO != 0));
        if (!in_hold) vmc_hold_since = 0;
        else if (!vmc_hold_since) vmc_hold_since = now ? now : 1;
        if (vmc_exists(VMC_DIR "/start")) {
            unlink(VMC_DIR "/start");
            if (vmc_in_game()) vmc_start("start now");
            else vmc_log("vm %s: start now asked out of a game: not started", VMC_SLUG);
        } else if (vmc_in_game() && in_hold && vmc_hold_since && now - vmc_hold_since >= VMC_HOLD_SETTLE_MS &&
                   (vmc_ram[VMC_RAM_LIT] & VMC_LIT_MASK))
            vmc_start("the game's video mode, the ball in its hold");
        if (!vmc_on) return;
    }
    if ((vmc_menu_active && vmc_menu_active()) || (vmc_spi_errors && vmc_spi_errors())) { vmc_end("CGC's menu came up", 0); return; }
    if (!vmc_in_game()) { vmc_end("the game is over", 0); return; }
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
    if (!more) vmc_end(vmc_e.outcome == 1 ? "won" : "lost", 1);
}

/* ------------------------------------------------------------------ drawing on the LCD -- */

/* the dots over the DMD's place: VMC_DMD_PITCH px a dot from (VMC_DMD_X, VMC_DMD_Y), round dots on black, RGB565 */
static void vmc_paint(uint8_t *fb, uint32_t pitch, uint32_t w, uint32_t h)
{
    static uint8_t mask[VMC_DMD_PITCH][VMC_DMD_PITCH];
    static int made;
    int r, c, y, x;
    if (!made) {   /* a round dot, its edge softened: coverage of each pixel of the cell, 4 x 4 samples */
        int R2 = (VMC_DMD_PITCH * VMC_DMD_PITCH * 16 * 16 * 19) / 100;   /* radius 0.436 of the pitch, squared, x 16^2 x 4 */
        for (y = 0; y < VMC_DMD_PITCH; y++)
            for (x = 0; x < VMC_DMD_PITCH; x++) {
                int n = 0, sy, sx;
                for (sy = 0; sy < 4; sy++)
                    for (sx = 0; sx < 4; sx++) {
                        int dy = (y * 4 + sy) * 2 + 1 - VMC_DMD_PITCH * 4, dx = (x * 4 + sx) * 2 + 1 - VMC_DMD_PITCH * 4;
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
                uint16_t *row = (uint16_t *)(fb + (size_t)(VMC_DMD_Y + r * VMC_DMD_PITCH + y) * pitch) + VMC_DMD_X + c * VMC_DMD_PITCH;
                for (x = 0; x < VMC_DMD_PITCH; x++) {
                    unsigned m = mask[y][x], R = d[0] * m / 255, G = d[1] * m / 255, B = d[2] * m / 255;
                    row[x] = (uint16_t)((R >> 3) << 11 | (G >> 2) << 5 | (B >> 3));
                }
            }
        }
}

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

/* CGC's own "freeze the game?" (sam_dmd_need_override): its menu or an error screen, and now a video mode */
static int vmc_need_override(void)
{
    return vmc_on || (vmc_spi_errors && vmc_spi_errors()) || (vmc_menu_active && vmc_menu_active());
}

/* ------------------------------------------------------------------ at load -- */

static void vmc_load_set(void)
{
    const uint8_t *b = VMC_SET;
    unsigned n, k;
    if (sizeof VMC_SET < 8 || memcmp(b, "VMDS", 4)) return;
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

__attribute__((constructor)) static void vmc_init(void)
{
    char exe[256];
    ssize_t n = readlink("/proc/self/exe", exe, sizeof exe - 1);
    uint32_t need, k;
    int err;
    static const int16_t bands[][2] = VMC_PHASE_BANDS;
    if (n <= 0) return;
    exe[n] = 0;
    if (!strstr(exe, VMC_PROGRAM)) return;                  /* launch.sh's nice, and anything else: nothing */
    need = vmc_sym("sam_dmd_need_override");
    vmc_spi_errors = (vmc_int_fn)(uintptr_t)vmc_sym("sam_spi_need_show_errors");
    vmc_menu_active = (vmc_int_fn)(uintptr_t)vmc_sym("sam_menu_active");
    vmc_get_sys = (vmc_sys_fn)(uintptr_t)vmc_sym("emu_getSys_Sw");
    vmc_get_pf = (vmc_pf_fn)(uintptr_t)vmc_sym("emu_getPF_Sw");
    vmc_ram = (uint8_t *)(uintptr_t)vmc_sym("CPU1Memory");
    if (!need || !vmc_spi_errors || !vmc_menu_active || !vmc_get_sys || !vmc_get_pf || !vmc_ram) {
        vmc_log("vm %s: this program is not the remake it was built for (a name is missing): the video mode stays off", VMC_SLUG);
        return;
    }
    err = vm_load(&vmc_e, VMC_PACK, (uint32_t)sizeof VMC_PACK);
    if (err) { vmc_log("vm %s: the pack did not load (%d at %d): the video mode stays off", VMC_SLUG, err, vmc_e.err_at); return; }
    vmc_load_set();
    if (!vm_pays_load(&vmc_pt, VMC_PAYS, VMC_NPAYS)) vm_pays_load(&vmc_pt, 0, 0);
    vm_dots_cfg_init(&vmc_cfg, VMC_BAND_TOP, VMD_COLOUR, 0);
    for (k = 0; k < sizeof bands / sizeof bands[0]; k++)
        if (bands[k][0] >= 0 && bands[k][0] < VM_MAX_PHASES) vmc_cfg.band_phase[bands[k][0]] = bands[k][1];
    if (!vmc_patch(need, (void *)vmc_need_override)) { vmc_log("vm %s: could not take CGC's freeze: off", VMC_SLUG); return; }
    vmc_ready = 1;
    vmc_log("vm %s: ready on %s - %s, %u bytes of pack, %u bytes of dots pictures", VMC_SLUG, VMC_GAME, VMC_TITLE,
            (unsigned)sizeof VMC_PACK, (unsigned)sizeof VMC_SET);
}

#endif
