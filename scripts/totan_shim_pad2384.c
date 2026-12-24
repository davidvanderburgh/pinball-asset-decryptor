/* Stands in for the Raspberry Pi and the playfield so that `pp` 0.992 (Tales of the Arabian Nights) can be played with
 * neither (PAD-2384).  Preloaded by totan_boot_pad2384.sh.  Everything is found by name in the game program.
 *
 *  - the display: libdrm's calls answered from here, with a plain file as the card, so the game's own drawing runs;
 *  - the machine: four balls, the trough, the shooter lane and the ejects, moved by the coils the game fires;
 *  - the player: /play.txt, one line each, times in ms of game loop:
 *        <ms> tap <switch>      a ball or a finger on a switch for 60 ms (the matrix number, 11..88; 1..8 the door)
 *        <ms> sw <switch> <0|1> a switch held
 *        <ms> plunge            the ball leaves the shooter lane      <ms> drain    a ball comes home
 *        <ms> shot <name>       the picture, as /shots/<name>.raw (1920 wide, RGB565)
 *        <ms> led <lamp>        write down the colour sent for that lamp (11..88) each time it changes, from now on
 *        <ms> settings      every operator setting as the game holds it now, one PADSET <id> <value> line each (PAD-2424)
 *        <ms> quit
 * The state, the scores and the coils are written to stderr as PAD lines whenever they change. */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#define W 1920
#define H 1080
#define FRAME (W * H * 2)
#define APART 0x400000                    /* a frame's place in the card's file: whole pages */

/* ---------------------------------------------------------------- the display card */
typedef struct { uint32_t clock; uint16_t h[5], v[5]; uint32_t vrefresh, flags, type; char name[32]; } Mode;
typedef struct { int nfb; uint32_t *fb; int ncrtc; uint32_t *crtc; int nconn; uint32_t *conn; int nenc; uint32_t *enc;
                 uint32_t minw, maxw, minh, maxh; } Res;
typedef struct { uint32_t id, enc, type, type_id; int state; uint32_t mmw, mmh; int subpixel; int nmodes; Mode *modes;
                 int nprops; uint32_t *props; uint64_t *vals; int nenc; uint32_t *encs; } Conn;
typedef struct { uint32_t id, type, crtc, crtcs, clones; } Enc;
typedef struct { uint32_t id, buffer, x, y, w, h; int valid; Mode mode; int gamma; } Crtc;
static uint32_t id_crtc = 30, id_conn = 31, id_enc = 32;
static Mode mode = {148500, {1920, 2008, 2052, 2200, 0}, {1080, 1084, 1089, 1125, 0}, 60, 0, 0, "1920x1080"};
static Res res = {0, 0, 1, &id_crtc, 1, &id_conn, 1, &id_enc, 1, 4096, 1, 4096};
static Conn conn = {31, 32, 11, 1, 1, 500, 280, 1, 1, &mode, 0, 0, 0, 1, &id_enc};
static Enc enc = {32, 2, 30, 1, 0};
static Crtc crtc;
static int handles, card = -1;

int drmGetCap(int fd, uint64_t cap, uint64_t *v) { (void)cap; card = fd; *v = 1; return 0; }
void *drmModeGetResources(int fd) { (void)fd; return &res; }
void drmModeFreeResources(void *p) { (void)p; }
void *drmModeGetConnector(int fd, uint32_t i) { (void)fd; (void)i; return &conn; }
void drmModeFreeConnector(void *p) { (void)p; }
void *drmModeGetEncoder(int fd, uint32_t i) { (void)fd; (void)i; return &enc; }
void drmModeFreeEncoder(void *p) { (void)p; }
void *drmModeGetCrtc(int fd, uint32_t i) { (void)fd; (void)i; crtc.id = 30; crtc.w = W; crtc.h = H; crtc.valid = 1; crtc.mode = mode; return &crtc; }
void drmModeFreeCrtc(void *p) { (void)p; }
int drmModeRmFB(int fd, uint32_t fb) { (void)fd; (void)fb; return 0; }
int drmModeAddFB(int fd, uint32_t w, uint32_t h, uint8_t d, uint8_t bpp, uint32_t pitch, uint32_t handle, uint32_t *id)
{ (void)fd; (void)w; (void)h; (void)d; (void)bpp; (void)pitch; *id = 100 + handle; return 0; }
int drmIoctl(int fd, unsigned long req, void *arg)
{
    uint32_t *a = arg;
    if ((req & 0xff) == 0xb2) {                 /* create: height, width, bpp, flags -> handle, pitch, size */
        a[4] = (uint32_t)++handles; a[5] = a[1] * a[2] / 8; *(uint64_t *)(a + 6) = (uint64_t)a[5] * a[0];
        if (ftruncate(fd, (off_t)APART * handles)) return -1;
    } else if ((req & 0xff) == 0xb3) *(uint64_t *)(a + 2) = (uint64_t)APART * (a[0] - 1);      /* map: handle -> offset */
    return 0;
}

/* ---------------------------------------------------------------- the machine */
#define SYS_FLIPPERS 0x6a
#define SYS_TILT 0x16c
static int (*sol_get)(int), (*players)(uint8_t *);
static uint8_t *(*scores)(void);
static uint8_t *sys, *z5, *led;
static struct { uint8_t byte, mask, pad[2]; int x, led; float c[3]; uint8_t more[32]; } *ledmap;
static void (*real_sleep)(int);
static uint32_t now;
static int home = 4, lane, lane_at, coil_was[64], up_at[90], watch[90];
static uint32_t watched[90];
static char *next;

static int lin(int w) { return w < 11 ? w : (w / 10 - 1) * 8 + w % 10 + 8; }
/* what the switch board would have sent: one bit a switch, in the 16 bytes its serial reports land in. The game
 * turns the light-beam switches round itself (flag 0x10), so those are given the way the board sees them. */
static uint8_t *z5io, *banks;
static int (*input_of)(int);
static uint8_t want[90];
static void set(int w, int v) { want[lin(w)] = v; }
static void report(void)
{
    int i;
    for (i = 1; i < 73; i++) {
        int z = input_of(i);
        if (z < 0 || z > 79) continue;
        /* the trough, cage and lamp-spin switches are light beams: they read closed until something blocks them */
        if (want[i] ^ ((i >= 25 && i <= 31) || i == 46) ^ ((*(int *)(z5io + z * 240 + 12) >> 4) & 1)) banks[z >> 3] |= 1 << (z & 7);
        else banks[z >> 3] &= ~(1 << (z & 7));
    }
}
static void trough(void) { int i; for (i = 0; i < 4; i++) set(32 + i, i < home); }
static void picture(const char *name);

/* four balls home, the coin door closed, and the switch that is always closed */
static void at_rest(void)
{
    int i;
    for (i = 1; i <= 88; i++) if (i < 9 || (i > 10 && i % 10 >= 1 && i % 10 <= 8)) set(i, 0);
    trough(); set(22, 1); set(24, 1);
}

static void play(void)
{
    char cmd[16], name[40]; unsigned at; int n, v, used;
    while (next && *next) {
        n = v = 0; name[0] = cmd[0] = 0; used = 0;
        if (sscanf(next, "%u %15s%n", &at, cmd, &used) < 2) break;
        if (now < at) return;
        sscanf(next + used, "%39s %d", name, &v); n = atoi(name);
        if (!strcmp(cmd, "tap")) { set(n, 1); up_at[n] = (int)now + 60; }
        else if (!strcmp(cmd, "sw")) set(n, v);
        else if (!strcmp(cmd, "plunge")) { lane = 0; set(18, 0); }
        else if (!strcmp(cmd, "drain")) { if (home < 4) home++; trough(); }
        else if (!strcmp(cmd, "shot")) picture(name);
        else if (!strcmp(cmd, "led")) { watch[n] = 1; watched[n] = 1; }
        else if (!strcmp(cmd, "settings")) {
            int (*get)(int) = dlsym(RTLD_DEFAULT, "z5_adj_get"), i;
            for (i = 0; i < 1024; i++) dprintf(2, "PADSET %d %d\n", i, get(i));
        }
        else if (!strcmp(cmd, "quit")) { dprintf(2, "PAD %u quit\n", now); _exit(0); }
        dprintf(2, "PAD %u > %s %s\n", now, cmd, name);
        next = strchr(next, '\n'); if (next) next++;
    }
}

static void tick(int a)
{
    static uint8_t was[8]; static int64_t score_was[4]; uint8_t st[8]; int i;
    real_sleep(a);
    now++;
    report();
    for (i = 0; i < 90; i++) if (up_at[i] && (int)now >= up_at[i]) { up_at[i] = 0; set(i, 0); }
    for (i = 1; i <= 36; i++) {
        int on = sol_get(i) != 0;
        if (on != coil_was[i]) {
            dprintf(2, "PAD %u coil %d %s\n", now, i, on ? "on" : "off");
            if (on && i == 9 && home && !lane) { home--; trough(); lane_at = (int)now + 300; }
        }
        coil_was[i] = on;
    }
    if (lane_at && (int)now >= lane_at) { lane_at = 0; lane = 1; set(18, 1); }
    st[0] = sys[SYS_FLIPPERS]; memcpy(st + 1, sys + SYS_TILT, 5); players(st + 6); st[7] = 0;
    if (memcmp(st, was, 8)) dprintf(2, "PAD %u flippers %02x tilt %d over %d ending %d up %d ball %d players %d\n", now, st[0], st[1], st[2], st[3], st[4], st[5], st[6]);
    memcpy(was, st, 8);
    for (i = 0; i < 5; i++) {                   /* the sound each of the engine's channels plays */
        static uint16_t snd_was[5]; uint16_t v; memcpy(&v, sys + 0x278 + 24 * i + 18, 2);
        if (v != snd_was[i]) dprintf(2, "PAD %u sound %d on channel %d\n", now, v, i); snd_was[i] = v;
    }
    for (i = 0; i < 4; i++) { int64_t v; memcpy(&v, scores() + 16 * i, 8); if (v != score_was[i]) dprintf(2, "PAD %u score%d %lld (%+lld)\n", now, i + 1, (long long)v, (long long)(v - score_was[i])); score_was[i] = v; }
    for (i = 11; i < 89; i++) if (watch[i]) {
        int l = lin(i) - 9, k; uint32_t c;
        for (k = 0; k < 73; k++) if (ledmap[k].byte == l / 8 && ledmap[k].mask == 1 << (l % 8)) break;
        if (k == 73) continue;
        memcpy(&c, led + ledmap[k].led * 304 + 268, 4); c &= 0xffffff;
        if (c != watched[i]) dprintf(2, "PAD %u lamp %d led %d %02x%02x%02x (own %d, set %d, scale %.2f)\n", now, i, ledmap[k].led, c & 255, c >> 8 & 255, c >> 16,
                *(int *)(led + ledmap[k].led * 304 + 0xf8), *(int *)(led + ledmap[k].led * 304 + 4), *(float *)(led + ledmap[k].led * 304 + 24));
        watched[i] = c;
    }
    play();
}

static uint32_t shown;
int drmModeSetCrtc(int fd, uint32_t c, uint32_t fb, uint32_t x, uint32_t y, uint32_t *cs, int n, void *m)
{
    void (**slot)(int);
    (void)fd; (void)c; (void)x; (void)y; (void)cs; (void)n; (void)m;
    shown = fb;
    if (!real_sleep && (z5 = dlsym(RTLD_DEFAULT, "z5"))) {
        slot = (void (**)(int))(z5 + 0x60000 + 28864);
        if (!*slot) return 0;
        z5io = dlsym(RTLD_DEFAULT, "g_z5io"); input_of = dlsym(RTLD_DEFAULT, "z5_io_map_input_wms_to_z5"); banks = (uint8_t *)dlsym(RTLD_DEFAULT, "z5_fast_get_switchbanks") - 0x14516c + 0x60b618; sol_get = dlsym(RTLD_DEFAULT, "z5_wmsio_sol_get");
        players = dlsym(RTLD_DEFAULT, "sys_get_players"); scores = dlsym(RTLD_DEFAULT, "NVP_get_scores");
        sys = dlsym(RTLD_DEFAULT, "sys"); led = dlsym(RTLD_DEFAULT, "g_z5_led"); ledmap = dlsym(RTLD_DEFAULT, "an_lamp_to_led_map");
        { int f = open("/play.txt", O_RDONLY); static char text[20000]; if (f >= 0 && read(f, text, sizeof text - 1) > 0) next = text; }
        real_sleep = *slot; *slot = tick;
        at_rest();                              /* before the game's own power-up test of its light beams */
        dprintf(2, "PAD the game loop is running\n");
    }
    return 0;
}

static void picture(const char *name)
{
    char p[80]; static uint8_t b[FRAME]; int f;
    snprintf(p, sizeof p, "/shots/%s.raw", name);
    if (shown > 100 && pread(card, b, FRAME, (off_t)APART * (shown - 101)) == FRAME && (f = open(p, O_WRONLY | O_CREAT | O_TRUNC, 0666)) >= 0) {
        if (write(f, b, FRAME) != FRAME) dprintf(2, "PAD picture not written\n");
        close(f);
    }
}
