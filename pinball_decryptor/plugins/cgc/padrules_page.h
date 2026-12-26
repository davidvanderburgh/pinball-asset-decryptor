/* padrules_page.h - the settings page (tools/padvm/padpage.h) on a Chicago Gaming remake or Pedretti's Tales of the
 * Arabian Nights (PAD-2519): the machine's side of it, for both libraries (padrules_cgc.c, padrules_z5.c).
 *
 * These games draw their dots as lamps on an LCD, in a picture of 16 bits a pixel they then ask the screen to show
 * (drmModeSetCrtc). They draw the next picture's dots into the one they have just had shown, a slice at a time, so a page
 * painted into the game's own pictures is drawn over while it is on the screen. The page has a picture of its own instead:
 * what is around the dots is copied from the game's, the page is painted over the dots' place, and the screen is given
 * that picture for the game's until the page closes. The game is not stopped and still sees its buttons: with no game on,
 * the flippers start nothing in it.
 *
 * The values are kept beside the game's program, in the folder where it keeps files of its own (samadj.bin, fram.bin).
 *
 * The library that includes this has, before it: cgr_title.h (CGR_SLUG, CGR_DMD_X, _Y, _PITCH, _CELL), cgr_log(),
 * CGR_PAGE and CGR_DATA (the page's table and the modes' data), and
 *   static int cgr_flipper(int id)    a flipper button by the number the port gives it: 1 = pressed
 *   static int cgr_menu_up(void)      the game's own menu, an error page or a video mode is on the screen
 */
#ifndef PADRULES_PAGE_H
#define PADRULES_PAGE_H

#include <limits.h>
#include <pthread.h>
#include <stdarg.h>

#ifndef VMD_W
#define VMD_W 128
#define VMD_H 32
#endif
#include "vm_total.h"
#include "vm_words.h"

#define CGP_FILE "pad_settings.cfg"

static int64_t cgp_now(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (int64_t)t.tv_sec * 1000 + t.tv_nsec / 1000000 + 1;
}

static void cgp_log(const char *fmt, ...)
{
    char line[300];
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(line, sizeof line, fmt, ap);
    va_end(ap);
    cgr_log(line);
}

/* the settings file (and the one it is written to first): beside the program */
static char cgp_path[300], cgp_new[310];
static int cgp_paths(void)
{
    ssize_t n;
    char *cut;
    if (cgp_path[0]) return 1;
    n = readlink("/proc/self/exe", cgp_path, sizeof cgp_path - sizeof CGP_FILE);
    if (n < 0) n = 0;
    cgp_path[n] = 0;
    cut = strrchr(cgp_path, '/');
    if (!cut) { cgp_path[0] = 0; return 0; }
    strcpy(cut + 1, CGP_FILE);
    {                                    /* a link (the emulator's): the file it points at is the one to replace */
        char to[PATH_MAX];
        if (realpath(cgp_path, to) && strlen(to) < sizeof cgp_path) strcpy(cgp_path, to);
    }
    snprintf(cgp_new, sizeof cgp_new, "%s.new", cgp_path);
    return 1;
}

static int pgh_read(char *b, int cap)
{
    int fd, n = 0, r;
    if (!cgp_paths() || (fd = open(cgp_path, O_RDONLY)) < 0) return -1;
    while (n < cap && (r = (int)read(fd, b + n, (size_t)(cap - n))) > 0) n += r;
    close(fd);
    return n;
}

/* the card's slow part, off the game's thread: these machines are switched off at the wall */
static void *cgp_sync(void *a)
{
    int fd = open(cgp_path, O_RDONLY);
    (void)a;
    if (fd >= 0) { fsync(fd); close(fd); }
    return 0;
}

static int pgh_write(const char *b, int n)
{
    pthread_t t;
    int fd, ok;
    if (!cgp_paths()) return 0;
    fd = open(cgp_new, O_WRONLY | O_CREAT | O_TRUNC, 0644);
    ok = fd >= 0 && write(fd, b, (size_t)n) == n;
    if (fd >= 0) close(fd);
    if (!ok || rename(cgp_new, cgp_path) != 0) return 0;
    if (!pthread_create(&t, 0, cgp_sync, 0)) pthread_detach(t);
    return 1;
}

#define PG_PAGE CGR_PAGE
#define PG_DATA CGR_DATA
#define PG_NOW() cgp_now()
#define PG_SLUG CGR_SLUG
#define PG_LOG cgp_log
#define PG_SNPRINTF snprintf
#include "padpage.h"

static int cgp_off;                      /* the screen has no room for the page's picture */

/* once a tick, after the rules know whether a game is on */
static void cgp_tick(int in_game)
{
    static uint8_t was[2];
    int id[2], i;
    if (!PG_PAGE.rows || cgp_off) return;
    id[0] = PG_PAGE.left; id[1] = PG_PAGE.right;
    for (i = 0; i < 2; i++) {
        uint8_t down = (uint8_t)(cgr_flipper(id[i]) != 0);
        if (down != was[i]) pg_button(i, down);
        was[i] = down;
    }
    if (cgr_menu_up()) {
        if (PG.open) pg_close("closed, the game's own screen came up");
        PG.held_at = 0;
        return;
    }
    pg_tick(in_game);
}

/* ------------------------------------------------------------------ the page on the LCD -- */

/* the 128 x 32 dots over the panel's place, round lamps on black: a dot is CGR_DMD_PITCH pixels, a lamp of the panel's
 * own grid CGR_DMD_CELL (half a dot where the panel is 256 x 64). Only the rows of dots that changed are painted, all of
 * them on a new picture: the screen's memory is slow. */
static void cgp_paint(uint8_t *fb, uint32_t pitch, uint32_t w, uint32_t h, int all)
{
    static uint16_t dot[16][CGR_DMD_PITCH][CGR_DMD_PITCH];
    static uint8_t sh[VMD_W * VMD_H], last[VMD_W * VMD_H];
    static int made;
    int r, c, y, x, s;
    if (!made) {                         /* a round lamp, its edge softened: 4 x 4 samples a pixel, radius 0.436 */
        int R2 = (CGR_DMD_CELL * CGR_DMD_CELL * 16 * 16 * 19) / 100;
        for (y = 0; y < CGR_DMD_PITCH; y++)
            for (x = 0; x < CGR_DMD_PITCH; x++) {
                int n = 0, sy, sx, cy = y % CGR_DMD_CELL, cx = x % CGR_DMD_CELL;
                for (sy = 0; sy < 4; sy++)
                    for (sx = 0; sx < 4; sx++) {
                        int dy = (cy * 4 + sy) * 2 + 1 - CGR_DMD_CELL * 4, dx = (cx * 4 + sx) * 2 + 1 - CGR_DMD_CELL * 4;
                        if (dx * dx * 4 + dy * dy * 4 <= R2) n++;
                    }
                for (s = 0; s < 16; s++) {
                    unsigned R = 255u * (unsigned)(n * s) / 240u, G = 122u * (unsigned)(n * s) / 240u;
                    dot[s][y][x] = (uint16_t)((R >> 3) << 11 | (G >> 2) << 5);
                }
            }
        made = 1;
    }
    if ((uint32_t)(CGR_DMD_X + VMD_W * CGR_DMD_PITCH) > w || (uint32_t)(CGR_DMD_Y + VMD_H * CGR_DMD_PITCH) > h) return;
    if (!pg_draw(sh)) return;
    for (r = 0; r < VMD_H; r++) {
        if (!all && !memcmp(last + r * VMD_W, sh + r * VMD_W, VMD_W)) continue;
        for (y = 0; y < CGR_DMD_PITCH; y++) {
            int Y = CGR_DMD_Y + r * CGR_DMD_PITCH + y;
            uint16_t *px;
            if (Y < 0) continue;         /* TOTAN's panel starts a little above the screen's top */
            px = (uint16_t *)(void *)(fb + (size_t)Y * pitch) + CGR_DMD_X;
            for (c = 0; c < VMD_W; c++, px += CGR_DMD_PITCH)
                memcpy(px, dot[sh[r * VMD_W + c] & 15][y], sizeof dot[0][0]);
        }
    }
    memcpy(last, sh, sizeof last);
}

/* The page's own picture, made the first time the page opens and kept: the same three calls the game makes its own with. */
#define CGP_MAKE_DUMB 0xC02064B2u        /* DRM_IOCTL_MODE_CREATE_DUMB: { u32 height, width, bpp, flags, handle, pitch; u64 size } */
#define CGP_MAP_DUMB 0xC01064B3u         /* DRM_IOCTL_MODE_MAP_DUMB: { u32 handle, pad; u64 offset } */
#define CGP_ROWS 32                      /* rows copied a frame: the whole screen at once would hold the game up */
static struct { uint8_t *p; uint32_t id, pitch, w, h, row; } cgp_own;

static int cgp_make(int fd, uint32_t w, uint32_t h)
{
    typedef int (*ioctl_fn)(int, unsigned long, void *);
    typedef int (*add_fn)(int, uint32_t, uint32_t, uint8_t, uint8_t, uint32_t, uint32_t, uint32_t *);
    ioctl_fn ask = (ioctl_fn)dlsym(RTLD_DEFAULT, "drmIoctl");
    add_fn add = (add_fn)dlsym(RTLD_DEFAULT, "drmModeAddFB");
    struct { uint32_t h, w, bpp, flags, handle, pitch; uint64_t size; } mk = { h, w, 16, 0, 0, 0, 0 };
    struct { uint32_t handle, pad; uint64_t offset; } at = { 0, 0, 0 };
    uint32_t id = 0;
    void *p;
    if (!ask || !add || ask(fd, CGP_MAKE_DUMB, &mk) != 0) return 0;
    at.handle = mk.handle;
    if (add(fd, w, h, 16, 16, mk.pitch, mk.handle, &id) != 0 || ask(fd, CGP_MAP_DUMB, &at) != 0) return 0;
    p = mmap(0, (size_t)mk.size, PROT_READ | PROT_WRITE, MAP_SHARED, fd, (off_t)at.offset);
    if (p == MAP_FAILED) return 0;
    cgp_own.p = (uint8_t *)p; cgp_own.id = id; cgp_own.pitch = mk.pitch; cgp_own.w = w; cgp_own.h = h;
    return 1;
}

/* The game asks for its picture fb, in memory at src, to be shown: the id of the one to show. */
static uint32_t cgp_show(int fd, uint32_t fb, const uint8_t *src, uint32_t pitch, uint32_t w, uint32_t h)
{
    uint32_t n, y;
    if (!PG.open) { cgp_own.row = 0; return fb; }
    if (!src || (!cgp_own.p && !cgp_make(fd, w, h)) || cgp_own.w != w || cgp_own.h != h) {
        cgp_off = 1;
        pg_close("closed, the screen has no room for it: it stays off until the next start");
        return fb;
    }
    if (cgp_own.row < h) {               /* a new page: the game's picture first, a few rows a frame */
        n = pitch < cgp_own.pitch ? pitch : cgp_own.pitch;
        for (y = 0; y < CGP_ROWS && cgp_own.row < h; y++, cgp_own.row++)
            memcpy(cgp_own.p + (size_t)cgp_own.row * cgp_own.pitch, src + (size_t)cgp_own.row * pitch, n);
        if (cgp_own.row < h) return fb;
        cgp_paint(cgp_own.p, cgp_own.pitch, w, h, 1);
    } else {
        cgp_paint(cgp_own.p, cgp_own.pitch, w, h, 0);
    }
    return cgp_own.id;
}

#ifndef __aarch64__
/* Which memory is the picture the screen is about to show? The game makes each one with a handle, a place to map it from
 * and an id for the screen, by calls that all pass here on their way to libdrm and libc. A video mode's library does the
 * same (vm_cgc_runtime.h); each hands the call on to the next. */
#define CGP_BUFS 16
static struct { uint32_t handle, offset; } cgp_maps[CGP_BUFS];
static struct { uint32_t offset; uint8_t *p; } cgp_mmaps[CGP_BUFS];
static struct { uint32_t id, handle, pitch, w, h; } cgp_fbs[CGP_BUFS];
static int cgp_nmaps, cgp_nmmaps, cgp_nfbs, cgp_drm_fd = -1;

static void cgp_note_map(unsigned long req, const void *arg)
{
    if ((uint32_t)req == CGP_MAP_DUMB && arg && cgp_nmaps < CGP_BUFS) {
        const uint32_t *a = (const uint32_t *)arg;
        cgp_maps[cgp_nmaps].handle = a[0]; cgp_maps[cgp_nmaps].offset = a[2]; cgp_nmaps++;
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
    if (fd >= 0 && !strcmp(path, "/dev/dri/card0")) cgp_drm_fd = fd;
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
    if (rc == 0 && fd == cgp_drm_fd) cgp_note_map(req, arg);
    return rc;
}

int drmIoctl(int fd, unsigned long req, void *arg)
{
    static int (*real)(int, unsigned long, void *);
    int rc;
    if (!real) real = (int (*)(int, unsigned long, void *))dlsym(RTLD_NEXT, "drmIoctl");
    rc = real ? real(fd, req, arg) : -1;
    if (rc == 0) cgp_note_map(req, arg);
    return rc;
}

void *mmap(void *addr, size_t len, int prot, int flags, int fd, off_t off)
{
    static void *(*real)(void *, size_t, int, int, int, off_t);
    void *p;
    if (!real) real = (void *(*)(void *, size_t, int, int, int, off_t))dlsym(RTLD_NEXT, "mmap");
    p = real(addr, len, prot, flags, fd, off);
    if (p != MAP_FAILED && fd >= 0 && fd == cgp_drm_fd && cgp_nmmaps < CGP_BUFS) {
        cgp_mmaps[cgp_nmmaps].offset = (uint32_t)off; cgp_mmaps[cgp_nmmaps].p = (uint8_t *)p; cgp_nmmaps++;
    }
    return p;
}

int drmModeAddFB(int fd, uint32_t w, uint32_t h, uint8_t depth, uint8_t bpp, uint32_t pitch, uint32_t bo, uint32_t *id)
{
    static int (*real)(int, uint32_t, uint32_t, uint8_t, uint8_t, uint32_t, uint32_t, uint32_t *);
    int rc;
    if (!real)
        real = (int (*)(int, uint32_t, uint32_t, uint8_t, uint8_t, uint32_t, uint32_t, uint32_t *))dlsym(RTLD_NEXT, "drmModeAddFB");
    rc = real ? real(fd, w, h, depth, bpp, pitch, bo, id) : -1;
    if (rc == 0 && id && bpp == 16 && cgp_nfbs < CGP_BUFS) {
        cgp_fbs[cgp_nfbs].id = *id; cgp_fbs[cgp_nfbs].handle = bo; cgp_fbs[cgp_nfbs].pitch = pitch;
        cgp_fbs[cgp_nfbs].w = w; cgp_fbs[cgp_nfbs].h = h; cgp_nfbs++;
    }
    return rc;
}

/* the picture fb is about to be shown: the id of the one to show for it */
static uint32_t cgp_frame(int fd, uint32_t fb)
{
    int i, j, k;
    if (!PG.open) return cgp_show(fd, fb, 0, 0, 0, 0);
    for (i = 0; i < cgp_nfbs; i++)
        for (j = 0; cgp_fbs[i].id == fb && j < cgp_nmaps; j++)
            for (k = 0; cgp_maps[j].handle == cgp_fbs[i].handle && k < cgp_nmmaps; k++)
                if (cgp_mmaps[k].offset == cgp_maps[j].offset)
                    return cgp_show(fd, fb, cgp_mmaps[k].p, cgp_fbs[i].pitch, cgp_fbs[i].w, cgp_fbs[i].h);
    return cgp_show(fd, fb, 0, 0, 0, 0);
}
#endif

#endif
