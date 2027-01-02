/* pad_boot_cgc.c - the boot menu of a Chicago Gaming multi-boot card (PAD-2514), built into pad_boot.so.
 *
 * Only the game program knows a remake's buttons and its settings chip, so the menu runs inside it: start.sh starts
 * the first version's program with this library in LD_PRELOAD. The program brings the boards and the screen up as
 * always, but its game stands still (the 6809 of Medieval Madness, Attack From Mars and Monster Bash through the
 * program's own "need override", Cactus Canyon's engine through its game loop hooks), so no coil fires and nothing
 * plays; the sounds of the menu take the place of the program's (PAD-2794: what it hands SDL to play is ours while the
 * menu is up). The menu is drawn over the dot-matrix picture. When a version is chosen the settings chip is handed over
 * (pad_boot_fram.h) and the program ends; start.sh then starts the version the chip belongs to.
 *
 *   $PAD_BOOT              the pad_boot folder: images.conf, first, media/, nv/, log.txt
 *   PAD_BOOT_FINISH=1      no menu: only a change of settings that was cut short is carried through
 *
 * With no list, one version, or a program without the functions this needs, it ends at once: start.sh goes on.
 */
#define _DEFAULT_SOURCE
#define RTLD_NEXT ((void *)-1l)
#include <dlfcn.h>
#include <elf.h>
#include <stdarg.h>
#include <stdlib.h>
#include <sys/mman.h>
#include <sys/syscall.h>
#include <time.h>
#include "vm_dots.h"
#include "vm_total.h"
#include "vm_words.h"
#include "pb_menu.h"
#include "pb_sound.h"
#include "pad_boot_fram.h"

#define SETTLE_MS 500                /* the boards' first answers: what they read before this is not a press */
#define NBUF 16
#define DMD_X 0                      /* the dot-matrix picture on the 1280 x 768 screen, the same on every remake */
#define DMD_Y 150
#define DMD_PITCH 10

typedef int (*fn_i)(int);
typedef int (*fn_ii)(int, int);
typedef void (*fn_v)(void);

static char home[PF_PATH - 80], nvdir[PF_PATH - 70], first[PB_SLUG];
static pb_t menu;
static pbs_t sound;
static int on, z5, finish_only;
static int running;                  /* the program is in its main loop: before that the boards are not set up yet */
static fn_ii get_sys;                /* emumm: a cabinet switch, bank and bit */
static fn_i get_sw;                  /* emumm: a WPC matrix switch; Z5: one of its own inputs */
static int32_t *swmap;               /* Z5: a WPC switch -> its own input */
static fn_i spi_cs, spi_setup, spi_x;
static fn_v cs_on, cs_off, spi_done;

static int64_t now_ms(void)
{
    struct timespec t;
    syscall(SYS_clock_gettime, CLOCK_MONOTONIC, &t);        /* glibc 2.13 has the function in librt, not here */
    return (int64_t)t.tv_sec * 1000 + t.tv_nsec / 1000000;
}

static void say(const char *what, const char *which)
{
    char path[PF_PATH];
    FILE *f = pf_path(path, home, "log", ".txt") ? fopen(path, "a") : NULL;
    if (!f) return;
    if (ftell(f) > 65536) { fclose(f); f = fopen(path, "w"); if (!f) return; }
    fprintf(f, "%s %s\n", what, which);
    fclose(f);
}

/* ---- the program's own functions, by name ---- */
static uint32_t sym(const char *want)
{
    static uint8_t *m;
    static off_t size;
    const Elf32_Ehdr *eh;
    const Elf32_Shdr *sh;
    int i;
    unsigned k;
    if (!m) {
        int fd = open("/proc/self/exe", O_RDONLY);
        if (fd < 0) return 0;
        size = lseek(fd, 0, SEEK_END);
        m = mmap(NULL, (size_t)size, PROT_READ, MAP_PRIVATE, fd, 0);
        close(fd);
        if (m == MAP_FAILED) m = NULL;
    }
    if (!m) return 0;
    eh = (const Elf32_Ehdr *)m;
    if (size < (off_t)sizeof *eh || !eh->e_shoff || eh->e_shoff + eh->e_shnum * sizeof *sh > (size_t)size) return 0;
    sh = (const Elf32_Shdr *)(m + eh->e_shoff);
    for (i = 0; i < eh->e_shnum; i++) {
        const Elf32_Sym *s = (const Elf32_Sym *)(m + sh[i].sh_offset);
        const char *str;
        if (sh[i].sh_type != SHT_SYMTAB) continue;
        str = (const char *)(m + sh[sh[i].sh_link].sh_offset);
        for (k = 0; k < sh[i].sh_size / sizeof *s; k++)
            if (s[k].st_value && !strcmp(str + s[k].st_name, want)) return s[k].st_value;
    }
    return 0;
}

/* the program's function `name` sends its callers to `to` */
static int send_to(const char *name, void *to)
{
    uint32_t a = sym(name), fn = (uint32_t)(uintptr_t)to;
    long pg = sysconf(_SC_PAGESIZE);
    uintptr_t p = a & ~1u, base = p & ~(uintptr_t)(pg - 1);
    if (!a || mprotect((void *)base, (size_t)pg * 2, PROT_READ | PROT_WRITE | PROT_EXEC)) return 0;
    if (a & 1) {
        uint16_t *t = (uint16_t *)p;
        if (p & 2) *t++ = 0xbf00;                           /* nop: the address after it must sit on a whole word */
        t[0] = 0xf8df; t[1] = 0xf000;                       /* ldr.w pc, [pc] */
        memcpy(t + 2, &fn, 4);
    } else {
        uint32_t *w = (uint32_t *)p;
        w[0] = 0xe51ff004;                                  /* ldr pc, [pc, #-4] */
        w[1] = fn;
    }
    mprotect((void *)base, (size_t)pg * 2, PROT_READ | PROT_EXEC);
    __builtin___clear_cache((char *)p, (char *)p + 12);
    return 1;
}

static int yes(void) { running = 1; return 1; }
static int nothing(void) { return 0; }
static int z5_loop(void) { running = 1; return 0; }

/* ---- the settings chip, as the program's own sam_fram_load / sam_fram_write talk to it ---- */
static void chip_open(void) { spi_cs(1); spi_setup(12000000); }

static void chip_rd_at(int at, uint8_t *buf, int n)
{
    int i;
    chip_open();
    cs_on(); spi_x(3); spi_x(at >> 8 & 0xff); spi_x(at & 0xff);
    for (i = 0; i < n; i++) buf[i] = (uint8_t)spi_x(0);
    cs_off(); spi_done();
}

static void chip_rd(uint8_t *buf, int n) { chip_rd_at(0, buf, n); }

static void chip_wr(int at, const uint8_t *p, int n)
{
    int i;
    chip_open();
    cs_on(); spi_x(6); cs_off();
    cs_on(); spi_x(2); spi_x(at >> 8 & 0xff); spi_x(at & 0xff);
    for (i = 0; i < n; i++) spi_x(p[i]);
    cs_off(); spi_done();
}

static const pf_chip chip = {chip_rd, chip_wr, say};

/* ---- the sounds ---- */
/* The programs mix their ROM's sounds far below full scale, each by its own amount, and scale them by the volume the
 * operator set: 0 to 31, kept in the settings chip (12 from the factory). `top`: the loudest sample the menu may reach
 * with the list's volume at 100 and the machine's at 12, so it sits beside the game's own sounds (measured, PAD-2794:
 * tools/cgc_emu/MULTIBOOT.md). */
static const struct { const char *data; int at, top, check; } LOUD[] = {
    {"appdata", 0x1d5d, 1300, 1}, {"afmdata", 0x1d24, 1800, 1}, {"mbdata", 0x1ccf, 2400, 1}, {"ccdata", 0x016c, 480, 0}};
#define LEVEL 12

static void sounds(const char *conf, int n)
{
    int i;
    pbs_load(&sound, &menu, conf, n);
    for (i = 0; i < sound.n; i++) {
        char path[PF_PATH];
        int fd = pf_path(path, home, "media/", sound.clip[i].name) ? open(path, O_RDONLY) : -1, ok = 0;
        if (fd >= 0) {
            off_t size = lseek(fd, 0, SEEK_END);
            void *p = size > 0 ? mmap(NULL, (size_t)size, PROT_READ, MAP_SHARED, fd, 0) : MAP_FAILED;
            close(fd);
            ok = p != MAP_FAILED && pbs_wav(&sound.clip[i], p, (uint32_t)size);
        }
        if (!ok) say("no sound from", sound.clip[i].name);
    }
}

static void loudness(void)                                  /* on the main thread: it reads the settings chip */
{
    unsigned i, k = z5 ? 3 : 0;
    uint8_t v[3];
    int level = LEVEL;
    for (i = 0; !z5 && i < 3; i++) if (!access(LOUD[i].data, F_OK)) k = i;
    chip_rd_at(LOUD[k].at, v, 3);
    if (!v[0] && !v[1] && !v[2]) level = LEVEL;              /* a blank chip: no game has written its settings yet */
    else if (v[0] <= 31 && (!LOUD[k].check || v[0] + v[2] == 255)) level = v[0];
    sound.gain = (int32_t)((int64_t)sound.vol * LOUD[k].top * level * 65536 / (100 * LEVEL * 32767));
}

typedef struct { int freq; uint16_t format; uint8_t channels, silence; uint16_t samples, pad; uint32_t size;
                 void (*callback)(void *, uint8_t *, int); void *userdata; } sdl_spec;       /* SDL 1.2's */
static int out_rate, out_ch;                                /* 0 channels: a form the menu does not play */

static void play(void *user, uint8_t *b, int n)             /* SDL asks for the next piece, on its own thread */
{
    int i, frames = out_ch ? n / 2 / out_ch : 0;
    (void)user;
    memset(b, 0, (size_t)n);
    while (frames > 0) {
        int16_t lr[512], *o = (int16_t *)b;
        int k = frames < 256 ? frames : 256;
        pbs_mix(&sound, lr, k, out_rate);
        for (i = 0; i < k; i++)
            if (out_ch == 2) { o[2 * i] = lr[2 * i]; o[2 * i + 1] = lr[2 * i + 1]; }
            else o[i] = (int16_t)((lr[2 * i] + lr[2 * i + 1]) / 2);
        b += k * 2 * out_ch;
        frames -= k;
    }
}

/* ---- the buttons ---- */
static int z5_switch(int linear)                            /* 1 = closed */
{
    int in = swmap[linear];
    return in >= 0 && in <= 0x60 && get_sw(in) == 1;
}

static int buttons(void)
{
    if (z5) return (z5_switch(0x84) ? 1 : 0) | (z5_switch(0x82) ? 2 : 0) | (z5_switch(11) ? 4 : 0);   /* F4 F2 13 */
    return (get_sys(1, 3) ? 1 : 0) | (get_sys(1, 1) ? 2 : 0) | (get_sw(13) || get_sw(11) ? 4 : 0);    /* or Launch */
}

/* ---- the picture ---- */
static struct { uint32_t handle; uint64_t offset; } maps[NBUF];
static struct { uint64_t offset; uint8_t *p; } mems[NBUF];
static struct { uint32_t id, handle, pitch, w, h; int clean; } fbs[NBUF];
static int nmaps, nmems, nfbs, drm = -1;

static uint8_t *pixels(uint32_t id, int *which)
{
    int i, j, k;
    for (i = 0; i < nfbs; i++)
        for (j = 0; fbs[i].id == id && j < nmaps; j++)
            for (k = 0; maps[j].handle == fbs[i].handle && k < nmems; k++)
                if (mems[k].offset == maps[j].offset) { *which = i; return mems[k].p; }
    return NULL;
}

static void paint(uint32_t id, const uint8_t *shade)
{
    static uint16_t lamp[16][DMD_PITCH][DMD_PITCH];
    static int made;
    int f = 0, r, c, x, y, s, cell = z5 ? 5 : 10;           /* Cactus Canyon's panel has 2 x 2 lamps to a dot */
    uint8_t *fb = pixels(id, &f);
    if (!fb || fbs[f].w < VMD_W * DMD_PITCH || fbs[f].h < DMD_Y + VMD_H * DMD_PITCH) return;
    if (!made) {                                            /* round lamps, their edges softened */
        int full = cell * cell * 16 * 16 * 19 / 100, sx, sy;
        for (y = 0; y < DMD_PITCH; y++)
            for (x = 0; x < DMD_PITCH; x++) {
                int n = 0;
                for (sy = 0; sy < 4; sy++)
                    for (sx = 0; sx < 4; sx++) {
                        int dy = (y % cell * 4 + sy) * 2 + 1 - cell * 4, dx = (x % cell * 4 + sx) * 2 + 1 - cell * 4;
                        if (dx * dx * 4 + dy * dy * 4 <= full) n++;
                    }
                for (s = 0; s < 16; s++) {
                    int lit = s ? s * 15 + 30 : 18;         /* an unlit lamp still shows a little, as on the glass */
                    int R = 255 * lit / 255 * n / 16, G = 112 * lit / 255 * n / 16, B = 8 * lit / 255 * n / 16;
                    lamp[s][y][x] = (uint16_t)(R >> 3 << 11 | G >> 2 << 5 | B >> 3);
                }
            }
        made = 1;
    }
    if (fbs[f].clean < 2) {                                 /* the rest of the screen: black */
        for (r = 0; r < (int)fbs[f].h; r++) memset(fb + (size_t)r * fbs[f].pitch, 0, fbs[f].w * 2);
        fbs[f].clean++;
    }
    for (r = 0; r < VMD_H; r++)
        for (y = 0; y < DMD_PITCH; y++) {
            uint16_t *row = (uint16_t *)(fb + (size_t)(DMD_Y + r * DMD_PITCH + y) * fbs[f].pitch) + DMD_X;
            for (c = 0; c < VMD_W; c++, row += DMD_PITCH)
                memcpy(row, lamp[shade[r * VMD_W + c] & 15][y], DMD_PITCH * 2);
        }
}

/* once a picture, just before the program puts it on the screen; everything in it runs on the program's main thread */
static void frame(uint32_t fb)
{
    static uint8_t shade[VMD_W * VMD_H];
    static int64_t t0;
    static int was, ready, sel, picked = -1;
    static unsigned moves;
    int64_t now = now_ms();
    int b, i;
    if (!running) {
        memset(shade, 0, sizeof shade);
        paint(fb, shade);
        return;
    }
    if (!t0) {
        char owner[64];
        t0 = now;
        if (!pf_finish(&chip, nvdir, first) || finish_only) _exit(0);
        if (!pf_word(nvdir, "owner", owner, sizeof owner)) owner[0] = 0;
        menu.wait = 1;
        pb_open(&menu, owner[0] ? owner : "", now);
        if (!owner[0]) menu.sel = menu.from = menu.def;
        sel = menu.sel;
        loudness();
        say("menu", "up");
    }
    b = buttons();
    if (!ready && now - t0 >= SETTLE_MS) { ready = 1; menu.wait = 0; was = b; menu.t_open = now; }
    if (ready) {
        for (i = 0; i < 3; i++) if ((b & ~was) >> i & 1) pb_press(&menu, i, now);
        was = b;
        i = pb_step(&menu, now);
        if (i >= 0) picked = i;
    }
    if (menu.sel != sel) { sel = menu.sel; moves++; }
    pbs_show(&sound, menu.sel, moves, picked >= 0);
    if (picked >= 0 && pbs_done(&sound, now)) {             /* once its sound has played out */
        say("chosen:", menu.slug[picked]);
        if (!pf_swap(&chip, nvdir, first, menu.slug[picked])) say("not started:", menu.slug[picked]);
        _exit(0);                                           /* start.sh starts whoever the settings chip belongs to */
    }
    pb_draw(&menu, shade, now);
    paint(fb, shade);
}

/* ---- the calls that lead to a picture ---- */
#define REAL(ret, name, ...) \
    static ret (*real)(__VA_ARGS__); \
    if (!real) real = (ret (*)(__VA_ARGS__))dlsym(RTLD_NEXT, #name)

int open(const char *path, int flags, ...)
{
    va_list ap;
    int mode, fd;
    REAL(int, open, const char *, int, ...);
    va_start(ap, flags);
    mode = va_arg(ap, int);
    va_end(ap);
    fd = real(path, flags, mode);
    if (fd >= 0 && !strcmp(path, "/dev/dri/card0")) drm = fd;
    return fd;
}

static void note_map(unsigned long req, const void *arg)    /* DRM_IOCTL_MODE_MAP_DUMB: a buffer's place in the device */
{
    const uint32_t *a = (const uint32_t *)arg;
    if ((uint32_t)req != 0xC01064B3u || !a || nmaps >= NBUF) return;
    maps[nmaps].handle = a[0];
    memcpy(&maps[nmaps].offset, a + 2, 8);
    nmaps++;
}

int ioctl(int fd, unsigned long req, ...)
{
    va_list ap;
    void *arg;
    int rc;
    REAL(int, ioctl, int, unsigned long, ...);
    va_start(ap, req);
    arg = va_arg(ap, void *);
    va_end(ap);
    rc = real(fd, req, arg);
    if (rc == 0 && fd == drm && fd >= 0) note_map(req, arg);
    return rc;
}

int drmIoctl(int fd, unsigned long req, void *arg)
{
    int rc;
    REAL(int, drmIoctl, int, unsigned long, void *);
    rc = real ? real(fd, req, arg) : -1;
    if (rc == 0) note_map(req, arg);
    return rc;
}

void *mmap(void *addr, size_t len, int prot, int flags, int fd, off_t off)
{
    void *p;
    REAL(void *, mmap, void *, size_t, int, int, int, off_t);
    p = real(addr, len, prot, flags, fd, off);
    if (p != MAP_FAILED && fd >= 0 && fd == drm && nmems < NBUF) {
        mems[nmems].offset = (uint64_t)(uint32_t)off;
        mems[nmems++].p = p;
    }
    return p;
}

int drmModeAddFB(int fd, uint32_t w, uint32_t h, uint8_t depth, uint8_t bpp, uint32_t pitch, uint32_t bo, uint32_t *id)
{
    int rc;
    REAL(int, drmModeAddFB, int, uint32_t, uint32_t, uint8_t, uint8_t, uint32_t, uint32_t, uint32_t *);
    rc = real ? real(fd, w, h, depth, bpp, pitch, bo, id) : -1;
    if (rc == 0 && id && bpp == 16 && nfbs < NBUF) {
        fbs[nfbs].id = *id; fbs[nfbs].handle = bo; fbs[nfbs].pitch = pitch; fbs[nfbs].w = w; fbs[nfbs].h = h;
        nfbs++;
    }
    return rc;
}

int drmModeSetCrtc(int fd, uint32_t crtc, uint32_t fb, uint32_t x, uint32_t y, uint32_t *conns, int n, void *mode)
{
    REAL(int, drmModeSetCrtc, int, uint32_t, uint32_t, uint32_t, uint32_t, uint32_t *, int, void *);
    if (on) frame(fb);
    return real ? real(fd, crtc, fb, x, y, conns, n, mode) : -1;
}

/* the program's sound: what it would play is left out, ours goes to the speakers in the form it asked for */
int SDL_OpenAudio(sdl_spec *want, sdl_spec *got)
{
    sdl_spec ours, *is;
    int rc;
    REAL(int, SDL_OpenAudio, sdl_spec *, sdl_spec *);
    if (!real) return -1;
    if (!on || !want) return real(want, got);
    ours = *want;
    ours.callback = play;
    out_ch = 0;
    rc = real(&ours, got);
    if (rc) return rc;
    want->size = ours.size;
    want->silence = ours.silence;
    is = got ? got : &ours;
    out_rate = is->freq;
    if (is->format == 0x8010 && is->freq >= 8000 && (is->channels == 1 || is->channels == 2)) out_ch = is->channels;
    if (got) { got->callback = want->callback; got->userdata = want->userdata; }
    return 0;
}

/* ---- at load ---- */
static void stop(const char *why)
{
    say("no menu:", why);
    _exit(0);
}

__attribute__((constructor)) static void pad_boot_init(void)
{
    static char conf[8192];
    char exe[PF_PATH], path[PF_PATH];
    const char *dir = getenv("PAD_BOOT"), *base;
    int n = (int)readlink("/proc/self/exe", exe, sizeof exe - 1), ok;
    exe[n > 0 ? n : 0] = 0;
    base = strrchr(exe, '/');
    base = base ? base + 1 : exe;
    z5 = !strcmp(base, "pin");
    if (!dir || !dir[0] || (!z5 && strcmp(base, "emumm"))) return;          /* nice, a shell: not the game */
    snprintf(home, sizeof home, "%s", dir);
    snprintf(nvdir, sizeof nvdir, "%s/nv", home);
    finish_only = getenv("PAD_BOOT_FINISH") != NULL;
    if (!pf_word(home, "first", first, sizeof first)) stop("no first version");
    n = pf_path(path, home, "images.conf", "") ? pf_get(path, conf, sizeof conf - 1) : -1;
    if (n <= 0) stop("no images.conf");
    pb_load(&menu, conf, n);
    if (menu.n < 2 && !finish_only) stop("nothing to choose from");
    if (z5) {
        get_sw = (fn_i)(uintptr_t)sym("z5_sw_get");
        swmap = (int32_t *)(uintptr_t)sym("z5_sw_wms_to_cgc_map");
        ok = get_sw && swmap;
        spi_cs = (fn_i)(uintptr_t)sym("z5_gpio_spi_cs"); spi_setup = (fn_i)(uintptr_t)sym("z5_spi_setup");
        spi_x = (fn_i)(uintptr_t)sym("z5_spix"); cs_on = (fn_v)(uintptr_t)sym("z5_spi_cs_on");
        cs_off = (fn_v)(uintptr_t)sym("z5_spi_cs_off"); spi_done = (fn_v)(uintptr_t)sym("z5_spi_done");
    } else {
        get_sys = (fn_ii)(uintptr_t)sym("emu_getSys_Sw");
        get_sw = (fn_i)(uintptr_t)sym("emu_getPF_Sw");
        ok = get_sys && get_sw;
        spi_cs = (fn_i)(uintptr_t)sym("gpio_spi_cs"); spi_setup = (fn_i)(uintptr_t)sym("spi_setup");
        spi_x = (fn_i)(uintptr_t)sym("spix"); cs_on = (fn_v)(uintptr_t)sym("spi_cs_on");
        cs_off = (fn_v)(uintptr_t)sym("spi_cs_off"); spi_done = (fn_v)(uintptr_t)sym("spi_done");
    }
    if (!ok || !spi_cs || !spi_setup || !spi_x || !cs_on || !cs_off || !spi_done) stop("a program this does not know");
    /* the game stands still, and nothing of the program writes the settings chip or opens CGC's own menu */
    ok = z5 ? send_to("game_gameloop", (void *)z5_loop) && send_to("game_gameloop_post_flip", (void *)nothing) &&
              send_to("game_gameloop_post_sleep", (void *)nothing) && send_to("z5_menu_gameloop", (void *)nothing) &&
              send_to("z5_fram_gameloop", (void *)nothing)
            : send_to("sam_dmd_need_override", (void *)yes) && send_to("sam_menu_main_process", (void *)nothing) &&
              send_to("sam_fram_update", (void *)nothing);
    if (!ok) stop("a program this cannot hold still");
    mkdir(nvdir, 0755);
    if (!finish_only) sounds(conf, n);
    on = 1;
}
